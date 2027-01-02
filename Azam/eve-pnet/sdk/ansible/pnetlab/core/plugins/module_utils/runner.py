# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

try:
    from ansible_collections.pnetlab.core.plugins.module_utils.pnetlab import api_call
except ImportError:
    from .pnetlab import api_call


def run_module_spec(spec, method, path, body=None, raw_body=None, expect_json=True):
    res = api_call(
        spec["url"],
        spec.get("token", ""),
        method,
        path,
        body=body,
        verify=spec.get("verify", True),
        raw_body=raw_body,
        expect_json=expect_json,
    )
    return {"changed": method.upper() in ("POST", "PUT", "PATCH", "DELETE"), "result": res}
