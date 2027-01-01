# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: pcap
short_description: Control containerless packet capture on a lab link
version_added: "2.0.0"
description:
  - Starts, stops, or queries bounded tcpdump captures via C(/api/v2/sessions/{sid}/links/{lid}/capture/{action}).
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
  link_id:
    description: Target link ID inside the session.
    type: str
    required: true
  action:
    description: Capture action to perform.
    type: str
    required: false
    default: status
    choices:
      - start
      - stop
      - status
  bpf:
    description: Optional BPF capture filter expression (used when O(action=start)).
    type: str
    required: false
    default: ""
  max_packets:
    description: Maximum packets to capture before stopping (used when O(action=start)).
    type: int
    required: false
    default: 500
"""

EXAMPLES = r"""
- name: Start ICMP capture
  pnetlab.core.pcap:
    url: https://192.168.1.23
    token: "{{ pnetlab_token }}"
    session_id: "1"
    link_id: "1"
    action: start
    bpf: icmp
    max_packets: 100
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
    action = params.get("action", "status")
    method = "POST" if action in ("start", "stop") else "GET"
    body = {"bpf": params.get("bpf", ""), "max_packets": params.get("max_packets", 500)} if action == "start" else None
    return run_module_spec(
        params,
        method,
        "/api/v2/sessions/%s/links/%s/capture/%s" % (params["session_id"], params["link_id"], action),
        body,
    )


def main():
    argument_spec = dict(
        url=dict(type="str", required=True),
        token=dict(type="str", required=False, default="", no_log=True),
        verify=dict(type="bool", required=False, default=True),
        session_id=dict(type="str", required=True),
        link_id=dict(type="str", required=True),
        action=dict(type="str", required=False, default="status", choices=["start", "stop", "status"]),
        bpf=dict(type="str", required=False, default=""),
        max_packets=dict(type="int", required=False, default=500),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=False)
    try:
        res = execute(module.params)
        module.exit_json(**res)
    except Exception as exc:
        module.fail_json(msg=str(exc))


if __name__ == "__main__":
    main()
