"""Official Zhejiang open-data gateway probe. No credentials in source.

Source: https://data.sx.gov.cn/kf/open/interface/detail/203229
The resource's own documentation takes precedence over this generic example.
"""
import argparse
import json
import os
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

BASE = "https://data.zjzwfw.gov.cn"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def request(path, params):
    url = BASE + path + "?" + urlencode(params)
    try:
        with build_opener(NoRedirect()).open(Request(url, headers={"Accept": "application/json, text/plain"}), timeout=20) as response:
            raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise ValueError("Response exceeds size limit; reduce page size.")
            return raw.decode("utf-8").strip()
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}") from None
    except (URLError, TimeoutError):
        raise RuntimeError("Gateway connection failed") from None

def call(interface_id, secret, extra, transport=request):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", interface_id):
        raise ValueError("Invalid interface ID")
    if "appsecret" in extra:
        raise ValueError("Use environment variable for the secret.")
    params = {
        "app_id": "sxkfyy",
        "interface_id": interface_id,
        "version": "1.0.1",
        "charset": "utf-8",
        "timestamp": str(int(time.time() * 1000)),
        "origin": "0",
        "biz_content": json.dumps({"appsecret": secret, **extra}, ensure_ascii=False, separators=(",", ":")),
    }
    sign = transport("/jimp/sign/createsign.do", params.copy())
    if not sign or len(sign) > 2048 or sign.startswith(("<", "{", "[")):
        raise RuntimeError("Unexpected signature response; inspect the approved interface documentation.")
    params["sign"] = sign
    result = json.loads(transport("/interface/gateway.do", params))
    if not isinstance(result, dict) or str(result.get("status")) != "1":
        raise RuntimeError("Gateway did not report success. Verify interface ID and authorization.")
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface-id", required=True)
    parser.add_argument("--page", type=int)
    parser.add_argument("--page-size", type=int, default=5)
    parser.add_argument("--params", default="{}", help="Additional documented business parameters as JSON")
    args = parser.parse_args()
    secret = os.environ.get("SX_APPSECRET")
    if not secret:
        parser.error("Set SX_APPSECRET in your local environment.")
    extra = json.loads(args.params)
    if not isinstance(extra, dict):
        parser.error("--params must be a JSON object")
    if args.page is not None:
        if args.page < 1 or not 1 <= args.page_size <= 100:
            parser.error("Page must be positive; page size 1–100.")
        extra.update(pageNum=str(args.page), pageSize=str(args.page_size))
    result = call(args.interface_id, secret, extra)
    data = result.get("data")
    # Print schema only, not raw vehicle records or credentials.
    print(json.dumps({
        "status": "success",
        "interface_id": args.interface_id,
        "response_keys": sorted(result.keys()),
        "data_type": type(data).__name__,
        "data_keys": sorted(data.keys()) if isinstance(data, dict) else None,
        "record_count": len(data) if isinstance(data, list) else None,
        "first_record_keys": sorted(data[0].keys()) if isinstance(data, list) and data and isinstance(data[0], dict) else None,
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError):
        print("Probe failed: verify network, credentials, interface ID, and documented request parameters.", file=sys.stderr)
        sys.exit(1)
