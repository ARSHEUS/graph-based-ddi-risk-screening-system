"""Launch the GBDIRSS v2 API without loading Phase 6/7 feature or prediction tables."""
from __future__ import annotations

import argparse
import errno
import logging
import time

from app.analysis_service import AnalysisServiceV2
from app.api import serve
from app.data_layer import DataLayerV2


def main():
    """Initialize read-only caches and start the local research interface."""
    parser = argparse.ArgumentParser(description="GBDIRSS v2 evidence-grounded API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    start = time.perf_counter()
    try:
        service = AnalysisServiceV2(DataLayerV2())
    except Exception as error:
        logging.getLogger("gbdirss.v2").error("startup_failed error_type=%s", type(error).__name__)
        raise SystemExit(1) from None
    service.startup_seconds = time.perf_counter() - start
    logging.getLogger("gbdirss.v2").info("startup_complete startup_seconds=%.3f model_tables_loaded=false", service.startup_seconds)
    try:
        serve(service, args.host, args.port)
    except OSError as error:
        logger = logging.getLogger("gbdirss.v2")
        if getattr(error, "winerror", None) == 10048 or error.errno == errno.EADDRINUSE:
            logger.error("server_start_failed reason=PORT_IN_USE port=%s hint=close_the_existing_server_or_choose_another_port", args.port)
        else:
            logger.error("server_start_failed host=%s port=%s error_type=%s", args.host, args.port, type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
