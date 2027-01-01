# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
name: inventory
short_description: Dynamic inventory plugin for PNetLab REST API v2
description:
  - Queries C(/api/v2/sessions/{session_id}/layer3_addresses) to build an Ansible inventory of live lab nodes.
version_added: "2.0.0"
author:
  - PNetLab eve-pnet Team (@azambasha1987)
options:
  plugin:
    description: Token ensuring this is a source file for the C(pnetlab.core.inventory) plugin.
    required: true
    type: str
    choices:
      - pnetlab.core.inventory
  url:
    description: Base URL of the PNetLab appliance (for example C(https://192.168.1.23)).
    required: true
    type: str
  token:
    description: PAT v2 bearer token with C(sessions:read) scope.
    required: false
    type: str
    default: ""
  session_id:
    description: Active PNetLab lab session ID.
    required: false
    type: str
    default: "1"
  verify:
    description: Validate TLS certificates when connecting over HTTPS.
    required: false
    type: bool
    default: true
"""

import json
import os

try:
    from ansible_collections.pnetlab.core.plugins.module_utils.pnetlab import api_call
except ImportError:
    from ..module_utils.pnetlab import api_call


def build_inventory(base_url, token, session_id, verify=True):
    entries = api_call(base_url, token, "GET", "/api/v2/sessions/%s/layer3_addresses" % session_id, verify=verify) or []
    inv = {"_meta": {"hostvars": {}}, "all": {"children": ["pnetlab"]}, "pnetlab": {"hosts": []}}
    for item in entries:
        nid = str(item.get("node_id") or item.get("mac") or "unknown")
        ips = item.get("ipv4") or []
        if not ips:
            continue
        inv["pnetlab"]["hosts"].append(nid)
        inv["_meta"]["hostvars"][nid] = {
            "ansible_host": ips[0],
            "pnetlab_mac": item.get("mac", ""),
            "pnetlab_session_id": session_id,
        }
    return inv


if __name__ == "__main__":
    print(json.dumps(build_inventory(
        os.environ["PNETLAB_URL"],
        os.environ.get("PNETLAB_TOKEN", ""),
        os.environ.get("PNETLAB_SESSION_ID", "1"),
        verify=os.environ.get("PNETLAB_VERIFY", "1") != "0",
    ), indent=2))
