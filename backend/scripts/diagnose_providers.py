"""Connectivity diagnostics for the market-data providers.

For each provider host it checks, separately: DNS resolution, a TCP
connection to port 443, the TLS handshake with normal certificate
verification, and one real HTTPS request to the documented public endpoint
the backend uses. Timings are reported for every step, plus the proxy
environment, so a failure can be traced to DNS, network, TLS, proxy,
geo-blocking (HTTP 451/403) or rate limiting (HTTP 429).

Read-only and light: one small request per provider. Never disables TLS
verification and prints no secrets (the CoinGecko key, if any, is only
reported as present/absent).

    python scripts/diagnose_providers.py          # human-readable
    python scripts/diagnose_providers.py --json   # machine-readable
"""

from __future__ import annotations

import json
import os
import socket
import ssl
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app.config import settings  # noqa: E402

CHECKS = {
    "binance": ("data-api.binance.vision", "https://data-api.binance.vision/api/v3/ping"),
    "coinbase": ("api.exchange.coinbase.com", "https://api.exchange.coinbase.com/products/BTC-USD/stats"),
    "coingecko": ("api.coingecko.com", "https://api.coingecko.com/api/v3/ping"),
}


def _ms(t0: float) -> int:
    return round((time.perf_counter() - t0) * 1000)


def diagnose(name: str, host: str, url: str) -> dict:
    out: dict = {"provider": name, "host": host, "url": url}
    t0 = time.perf_counter()
    try:
        addrs = sorted({a[4][0] for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        out["dns"] = {"ok": True, "ms": _ms(t0), "addresses": addrs[:4]}
    except OSError as e:
        out["dns"] = {"ok": False, "ms": _ms(t0), "error": f"{type(e).__name__}: {e}"}
        return out
    t0 = time.perf_counter()
    try:
        sock = socket.create_connection((host, 443), timeout=10)
        out["tcp"] = {"ok": True, "ms": _ms(t0)}
    except OSError as e:
        out["tcp"] = {"ok": False, "ms": _ms(t0), "error": f"{type(e).__name__}: {e}"}
        return out
    t0 = time.perf_counter()
    try:
        ctx = ssl.create_default_context()  # normal verification, never disabled
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            cert = tls.getpeercert()
            out["tls"] = {"ok": True, "ms": _ms(t0), "version": tls.version(),
                          "expires": cert.get("notAfter"), "issuer": dict(x[0] for x in cert.get("issuer", ()))}
    except (OSError, ssl.SSLError) as e:
        out["tls"] = {"ok": False, "ms": _ms(t0), "error": f"{type(e).__name__}: {e}"}
        return out
    headers = {"Accept": "application/json", "User-Agent": "CryptoSentinel/2.0 diagnostics"}
    if name == "coingecko" and settings.coingecko_api_key:
        headers["x-cg-demo-api-key"] = settings.coingecko_api_key
    t0 = time.perf_counter()
    try:
        r = httpx.get(url, headers=headers, timeout=httpx.Timeout(15.0, connect=10.0))
        out["http"] = {"ok": r.status_code == 200, "ms": _ms(t0), "status": r.status_code, "bytes": len(r.content),
                       "note": {451: "geo-blocked by provider", 403: "forbidden (possibly regional block)", 429: "rate limited"}.get(r.status_code)}
    except httpx.HTTPError as e:
        out["http"] = {"ok": False, "ms": _ms(t0), "error": f"{type(e).__name__}: {str(e)[:160]}"}
    return out


def main() -> int:
    env = {k: ("set" if os.environ.get(k) else "not set") for k in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")}
    results = [diagnose(n, h, u) for n, (h, u) in CHECKS.items()]
    report = {"python": sys.version.split()[0], "httpx": httpx.__version__, "openssl": ssl.OPENSSL_VERSION,
              "proxy_env": env, "coingecko_key": "present" if settings.coingecko_api_key else "absent", "results": results}
    if "--json" in sys.argv:
        print(json.dumps(report, indent=1))
    else:
        print(f"Python {report['python']}, httpx {report['httpx']}, {report['openssl']}")
        print("Proxy/CA environment:", ", ".join(f"{k}={v}" for k, v in env.items()))
        for r in results:
            steps = []
            for step in ("dns", "tcp", "tls", "http"):
                s = r.get(step)
                if s is None:
                    steps.append(f"{step}: skipped")
                elif s["ok"]:
                    extra = f" HTTP {s['status']}" if step == "http" else f" {s.get('version', '')}" if step == "tls" else ""
                    steps.append(f"{step}: ok {s['ms']} ms{extra}")
                else:
                    steps.append(f"{step}: FAILED {s.get('error') or ('HTTP ' + str(s.get('status')) + ' ' + str(s.get('note') or ''))}")
            print(f"\n{r['provider']:<10} {r['host']}\n  " + "\n  ".join(steps))
    return 0 if all((r.get("http") or {}).get("ok") for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
