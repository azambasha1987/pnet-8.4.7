# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

import json
import ssl
import urllib.request


def api_call(base_url, token, method, path, body=None, verify=True, raw_body=None, expect_json=True):
    url = base_url.rstrip("/") + path
    headers = {"Accept": "application/json" if expect_json else "*/*"}
    if token:
        headers["Authorization"] = "Bearer %s" % token
    data = None
    if raw_body is not None:
        data = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
        headers["Content-Type"] = "application/x-yaml"
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    ctx = None
    if url.lower().startswith("https://") and not verify:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        raw = resp.read()
        if not raw:
            return None
        txt = raw.decode("utf-8", errors="replace")
        if not expect_json:
            return txt
        parsed = json.loads(txt)
        return parsed.get("data", parsed) if isinstance(parsed, dict) else parsed
