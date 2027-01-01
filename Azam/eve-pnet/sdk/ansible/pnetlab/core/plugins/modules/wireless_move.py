# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: wireless_move
short_description: Move a wireless node on the RF canvas
version_added: "2.0.0"
description:
  - Updates a station or AP canvas position via C(POST /api/v2/wireless/nodes/{sid}/{nid}/position) to trigger roaming or range deauth.
author:
  - PNetLab eve-pnet Team (@azambasha1987)
options:
  url:
    description: Base URL of the PNetLab appliance (for example C(https://192.168.1.23)).
    type: str
    required: true
  token:
    description: Scoped PAT v2 bearer token (C(pnl_pat_...)).
    type: str
    required: false
    default: ""
  verify:
    description: Validate TLS certificates when connecting over HTTPS.
    type: bool
    required: false
    default: true
  session_id:
    description: Active PNetLab lab session ID.
    type: str
    required: true
  node_id:
    description: Target wireless node ID.
    type: str
    required: true
  left:
    description: New horizontal X coordinate on the canvas.
    type: int
    required: true
  top:
    description: New vertical Y coordinate on the canvas.
    type: int
    required: true
"""

EXAMPLES = r"""
- name: Move STA1 to trigger roaming
  pnetlab.core.wireless_move:
    url: https://192.168.1.23
    token: "{{ pnetlab_token }}"
    session_id: "1"
    node_id: sta1
    left: 250
    top: 180
"""

RETURN = r"""
changed:
  description: Whether the API request performed a mutating HTTP method.
  returned: always
  type: bool
  sample: true
result:
  description: Raw data payload returned by the PNetLab REST API v2 endpoint.
  returned: always
  type: raw
"""

try:
    from ansible.module_utils.basic import AnsibleModule
except ImportError:
    AnsibleModule = None

try:
    from ansible_collections.pnetlab.core.plugins.module_utils.runner import run_module_spec
except ImportError:
    from ..module_utils.runner import run_module_spec


def execute(params):
    return run_module_spec(
        params,
        "POST",
        "/api/v2/wireless/nodes/%s/%s/position" % (params["session_id"], params["node_id"]),
        {"left": params["left"], "top": params["top"]},
    )


def main():
    argument_spec = dict(
        url=dict(type="str", required=True),
        token=dict(type="str", required=False, default="", no_log=True),
        verify=dict(type="bool", required=False, default=True),
        session_id=dict(type="str", required=True),
        node_id=dict(type="str", required=True),
        left=dict(type="int", required=True),
        top=dict(type="int", required=True),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=False)
    try:
        res = execute(module.params)
        module.exit_json(**res)
    except Exception as exc:
        module.fail_json(msg=str(exc))


if __name__ == "__main__":
    main()
