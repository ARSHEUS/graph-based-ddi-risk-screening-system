"""Dependency-free JSON HTTP API (POST /analyze, GET /health)."""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .validation import RequestValidationError

LOGGER = logging.getLogger("gbdirss.phase10")
MAX_BODY_BYTES = 16_384


def handle_json_request(raw: bytes, service):
    """Decode, validate, and analyze one request without returning internal errors."""
    # Correlate the request while keeping medicine names out of application logs.
    request_id = uuid.uuid4().hex
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        if len(raw) > MAX_BODY_BYTES:
            return 413, {"status":"error","error":{"code":"REQUEST_TOO_LARGE","message":"Request body exceeds the allowed size."},"request_id":request_id}
        try:
            payload=json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RequestValidationError("MALFORMED_REQUEST", "Request body must contain valid UTF-8 JSON.")
        result=service.analyze(payload)
        status=200 if result.get("status")=="success" else 422
        result["request_id"]=request_id
        result["generated_at_utc"]=timestamp
        LOGGER.info("request_id=%s timestamp=%s input_count=%s validation=PASS result=%s error=none",
                    request_id, timestamp, len(payload.get("medicines", [])) if isinstance(payload,dict) and isinstance(payload.get("medicines"),list) else "unknown", result.get("status"))
        return status,result
    except RequestValidationError as exc:
        body={"status":"validation_error","error":{"code":exc.code,"message":exc.message},"request_id":request_id,"generated_at_utc":timestamp}
        LOGGER.info("request_id=%s timestamp=%s input_count=unknown validation=FAIL result=none error=%s",request_id,timestamp,exc.code)
        return 422,body
    except Exception:
        LOGGER.exception("request_id=%s timestamp=%s input_count=unknown validation=PASS result=none error=INTERNAL_ERROR",request_id,timestamp)
        return 503,{"status":"error","error":{"code":"ANALYSIS_UNAVAILABLE","message":"The analysis service could not complete this request."},"request_id":request_id,"generated_at_utc":timestamp}


def make_handler(service):
    # Bind the service into a small standard-library HTTP handler for the public routes.
    class Handler(BaseHTTPRequestHandler):
        server_version="GBDIRSS/Phase10"
        sys_version=""
        def _send(self,status,body):
            encoded=json.dumps(body,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
            self.send_response(status); self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(encoded))); self.send_header("Cache-Control","no-store")
            self.end_headers(); self.wfile.write(encoded)
        def do_GET(self):
            if self.path!="/health": self._send(404,{"status":"error","error":{"code":"NOT_FOUND","message":"Route not found."}}); return
            self._send(200,{"status":"ok","service":"GBDIRSS","phase":10})
        def do_POST(self):
            # Enforce route, content-length, size, and content-type before reading JSON.
            if self.path!="/analyze": self._send(404,{"status":"error","error":{"code":"NOT_FOUND","message":"Route not found."}}); return
            try: length=int(self.headers.get("Content-Length","-1"))
            except ValueError: length=-1
            if length<0: self._send(400,{"status":"validation_error","error":{"code":"MALFORMED_REQUEST","message":"A valid Content-Length is required."}}); return
            if length>MAX_BODY_BYTES: self._send(413,{"status":"error","error":{"code":"REQUEST_TOO_LARGE","message":"Request body exceeds the allowed size."}}); return
            content_type=self.headers.get("Content-Type","").split(";",1)[0].strip().lower()
            if content_type!="application/json": self._send(415,{"status":"validation_error","error":{"code":"UNSUPPORTED_CONTENT_TYPE","message":"Use application/json."}}); return
            status,body=handle_json_request(self.rfile.read(length),service); self._send(status,body)
        def log_message(self,fmt,*args):
            # Avoid the standard HTTP log, which includes URL/query details.
            return
    return Handler


def serve(service,host="127.0.0.1",port=8000):
    server=ThreadingHTTPServer((host,port),make_handler(service))
    try: server.serve_forever()
    finally: server.server_close()
