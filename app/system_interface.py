"""Stable Phase 10 service facade and startup entry point."""
from __future__ import annotations

import argparse
import logging
import time
from .data_layer_model import DataLayer
from .analysis_service_model import AnalysisService


def create_service():
    start=time.perf_counter()
    data=DataLayer()
    data.startup_seconds=time.perf_counter()-start
    return AnalysisService(data)


def main():
    parser=argparse.ArgumentParser(description="GBDIRSS frozen-evidence analysis interface")
    parser.add_argument("--host",default="127.0.0.1",help="Bind host; loopback is the default.")
    parser.add_argument("--port",type=int,default=8000)
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from .api_model import serve
    try:
        service=create_service()
    except Exception as exc:
        logging.getLogger("gbdirss.phase10").error("startup_failed error_type=%s message=%s",type(exc).__name__,str(exc))
        raise SystemExit(1)
    logging.getLogger("gbdirss.phase10").info("startup_complete startup_seconds=%.3f cache=read_only",service.startup_seconds)
    serve(service,args.host,args.port)


if __name__=="__main__": main()
