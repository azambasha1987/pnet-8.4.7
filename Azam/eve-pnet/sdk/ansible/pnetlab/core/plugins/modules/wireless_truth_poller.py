# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: wireless_truth_poller
short_description: Configure or list the wireless truth auto-poller
version_added: "2.0.0"
description:
  - Configures background guest 802.11 truth polling via C(PUT /api/v2/wireless/truth/{sid}/poller) or lists active targets with O(mode=list).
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
  mode:
    description: Operation mode (C(present) configures a poller target; C(list) retrieves active targets).
    type: str
    required: false
    default: present
    choices:
      - present
      - list
  node_id:
    description: Wireless node ID to poll (required when O(mode=present)).
    type: str
    required: false
  role:
    description: Node wireless role.
    type: str
    required: false
    default: sta
    choices:
      - sta
      - ap
  ifc:
    description: Wireless interface name inside the guest.
    type: str
    required: false
    default: wlan0
  interval_s:
    description: Polling interval in seconds (5..300).
    type: int
    required: false
    default: 30
  enabled:
    description: Enable or disable background polling for the node.
    type: bool
    required: false
    default: true
  target:
    description: Optional console socket or C(host:port) override.
    type: str
    required: false
"""

EXAMPLES = r"""
- name: Enable 15s truth auto-polling for STA1
  pnetlab.core.wireless_truth_poller:
    url: https://192.168.1.23
    token: "{{ pnetlab_token }}"
    session_id: "1"
    node_id: "2"
    role: sta
    interval_s: 15
    enabled: true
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
    sid = params["session_id"]
    if params.get("mode", params.get("state")) == "list":
        return run_module_spec(params, "GET", "/api/v2/wireless/truth/%s/poller" % sid)
    body = {
        "node_id": str(params["node_id"]),
        "role": params.get("role", "sta"),
        "ifc": params.get("ifc", "wlan0"),
        "interval_s": int(params.get("interval_s", 30)),
        "enabled": bool(params.get("enabled", True)),
    }
    if params.get("target"):
        body["target"] = params["target"]
    return run_module_spec(params, "PUT", "/api/v2/wireless/truth/%s/poller" % sid, body)


def main():
    argument_spec = dict(
        url=dict(type="str", required=True),
        token=dict(type="str", required=False, default="", no_log=True),
        verify=dict(type="bool", required=False, default=True),
        session_id=dict(type="str", required=True),
        mode=dict(type="str", required=False, default="present", choices=["present", "list"]),
        node_id=dict(type="str", required=False),
        role=dict(type="str", required=False, default="sta", choices=["sta", "ap"]),
        ifc=dict(type="str", required=False, default="wlan0"),
        interval_s=dict(type="int", required=False, default=30),
        enabled=dict(type="bool", required=False, default=True),
        target=dict(type="str", required=False),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=False)
    try:
        res = execute(module.params)
        module.exit_json(**res)
    except Exception as exc:
        module.fail_json(msg=str(exc))


if __name__ == "__main__":
    main()
