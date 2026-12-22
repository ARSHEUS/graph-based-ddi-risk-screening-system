"""Dependency-free JSON HTTP API for the v2 evidence-grounded interface."""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from pathlib import Path

from .config import APP_VERSION, MAX_BODY_BYTES, SCHEMA_VERSION, data_manifest_sha256
from .report_pdf import build_report_pdf
from .validation import RequestValidationError

LOGGER = logging.getLogger("gbdirss.v2")
WEB_ROOT = Path(__file__).resolve().parents[1] / "frontend"
STATIC_FILES = {"/": ("index.html", "text/html; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/ui_logic.mjs": ("ui_logic.mjs", "text/javascript; charset=utf-8"),
                "/styles.css": ("styles.css", "text/css; charset=utf-8"),
                "/vendor/cytoscape.min.js": ("vendor/cytoscape.min.js", "text/javascript; charset=utf-8"),
                "/assets/gbdirss-logo.png": ("assets/gbdirss-logo.png", "image/png"),
                "/assets/sources/nlm-logo.jpg": ("assets/sources/nlm-logo.jpg", "image/jpeg"),
                "/assets/sources/ddinter-medicine-icon.jpg": ("assets/sources/ddinter-medicine-icon.jpg", "image/jpeg"),
                "/assets/sources/drugbank-logo.jpg": ("assets/sources/drugbank-logo.jpg", "image/jpeg"),
                "/downloads/A_comprehensive_review_of_deep_learning-based_approaches_for_drug-drug_interaction_prediction.pdf": (
                    "downloads/A_comprehensive_review_of_deep_learning-based_approaches_for_drug-drug_interaction_prediction.pdf", "application/pdf")}


def handle_json_request(raw: bytes, service):
    """Return a sanitized API response and privacy-minimal request log."""
    request_id = uuid.uuid4().hex
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    count = "unknown"
    try:
        if len(raw) > MAX_BODY_BYTES:
            return 413, {"status": "error", "error": {"code": "REQUEST_TOO_LARGE", "message": "Request body exceeds the allowed size."}, "request_id": request_id, "schema_version": SCHEMA_VERSION}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            raise RequestValidationError("MALFORMED_REQUEST", "Request body must contain valid UTF-8 JSON.")
        if isinstance(payload, dict) and isinstance(payload.get("medicines"), list):
            count = len(payload["medicines"])
        result = service.analyze(payload)
        result["request_id"], result["generated_at_utc"], result["schema_version"] = request_id, timestamp, SCHEMA_VERSION
        code = 200 if result.get("status") == "success" else 422
        LOGGER.info("request_id=%s timestamp=%s input_count=%s validation=PASS result=%s error=none", request_id, timestamp, count, result.get("status"))
        return code, result
    except RequestValidationError as exc:
        LOGGER.info("request_id=%s timestamp=%s input_count=%s validation=FAIL result=none error=%s", request_id, timestamp, count, exc.code)
        return 422, {"status": "validation_error", "error": {"code": exc.code, "message": exc.message}, "request_id": request_id, "generated_at_utc": timestamp, "schema_version": SCHEMA_VERSION}
    except Exception:
        LOGGER.exception("request_id=%s timestamp=%s input_count=%s validation=PASS result=none error=INTERNAL_ERROR", request_id, timestamp, count)
        return 503, {"status": "error", "error": {"code": "ANALYSIS_UNAVAILABLE", "message": "The analysis service could not complete this request."}, "request_id": request_id, "generated_at_utc": timestamp, "schema_version": SCHEMA_VERSION}


def make_handler(service):
    """Bind the service to health, exact-prefix suggestions, and analysis routes."""
    class Handler(BaseHTTPRequestHandler):
        server_version = "GBDIRSS/v2"
        sys_version = ""

        def _send(self, status, body, head_only=False):
            body.setdefault("schema_version", SCHEMA_VERSION)
            encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'")
            self.end_headers()
            if not head_only:
                self.wfile.write(encoded)

        def do_GET(self):
            route = urlsplit(self.path)
            if route.path in STATIC_FILES:
                relative, content_type = STATIC_FILES[route.path]
                try:
                    content = (WEB_ROOT / relative).read_bytes()
                except OSError:
                    return self._send(503, {"status": "error", "error": {"code": "INTERFACE_UNAVAILABLE", "message": "The local interface asset is unavailable."}})
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                if content_type == "application/pdf":
                    self.send_header("Content-Disposition", f'attachment; filename="{Path(relative).name}"')
                self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'self'")
                self.end_headers()
                self.wfile.write(content)
                return
            if route.path == "/health":
                return self._send(200, {"status": "ok", "service": "GBDIRSS", "phase": "v2", "app_version": APP_VERSION,
                                        "data_manifest_sha256": data_manifest_sha256()})
            if route.path == "/suggest":
                query = parse_qs(route.query, keep_blank_values=True).get("q", [""])[0]
                return self._send(200, {"results": service.suggest(query)})
            return self._send(404, {"status": "error", "error": {"code": "NOT_FOUND", "message": "Route not found."}})

        def do_POST(self):
            if self.path not in {"/analyze", "/report.pdf"}:
                return self._send(404, {"status": "error", "error": {"code": "NOT_FOUND", "message": "Route not found."}})
            try:
                size = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                size = -1
            if size < 0:
                return self._send(400, {"status": "validation_error", "error": {"code": "MALFORMED_REQUEST", "message": "A valid Content-Length is required."}})
            if size > MAX_BODY_BYTES:
                return self._send(413, {"status": "error", "error": {"code": "REQUEST_TOO_LARGE", "message": "Request body exceeds the allowed size."}})
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                return self._send(415, {"status": "validation_error", "error": {"code": "UNSUPPORTED_CONTENT_TYPE", "message": "Use application/json."}})
            status, body = handle_json_request(self.rfile.read(size), service)
            if self.path == "/analyze" or status != 200:
                return self._send(status, body)
            try:
                pdf = build_report_pdf(body)
            except Exception:
                LOGGER.exception("report_pdf_generation_failed request_id=%s", body.get("request_id", "unknown"))
                return self._send(503, {"status": "error", "error": {"code": "REPORT_GENERATION_FAILED", "message": "The report could not be generated. Please try again."}})
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(pdf)))
            self.send_header("Content-Disposition", 'attachment; filename="GBDIRSS_Regimen_Evidence_Report.pdf"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            self.end_headers()
            self.wfile.write(pdf)

        def do_HEAD(self):
            """Reject HEAD consistently instead of serving implicit handler defaults."""
            self._send(405, {"status": "error", "error": {"code": "METHOD_NOT_ALLOWED", "message": "Use GET or POST for this route."}}, head_only=True)

        def do_OPTIONS(self):
            """Reject cross-origin preflight because the service is same-origin only."""
            self._send(405, {"status": "error", "error": {"code": "METHOD_NOT_ALLOWED", "message": "This local service does not enable cross-origin requests."}})

        def log_message(self, fmt, *args):
            return
    return Handler


def serve(service, host="127.0.0.1", port=8000):
    """Start the standard-library threaded local HTTP service."""
    server = ThreadingHTTPServer((host, port), make_handler(service))
    LOGGER.info("http_server_listening url=http://%s:%s/", host, server.server_address[1])
    try:
        server.serve_forever()
    finally:
        server.server_close()
