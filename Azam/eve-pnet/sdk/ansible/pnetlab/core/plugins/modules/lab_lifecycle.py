# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: lab_lifecycle
short_description: Generate day-0 bootstrap configs for a lab session
version_added: "2.0.0"
description:
  - Calls C(/api/v2/sessions/{sid}/bootstrap) to generate idempotent day-0 stub configs for nodes.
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
  nodes:
    description: List of node bootstrap descriptors.
    type: list
    elements: dict
    required: false
    default: []
"""

EXAMPLES = r"""
- name: Bootstrap session nodes
  pnetlab.core.lab_lifecycle:
    url: https://192.168.1.23
    token: "{{ pnetlab_token }}"
    session_id: "1"
    nodes:
      - id: "1"
        hostname: R1
        template: iol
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
        "/api/v2/sessions/%s/bootstrap" % params["session_id"],
        {"nodes": params.get("nodes", [])},
    )


def main():
    argument_spec = dict(
        url=dict(type="str", required=True),
        token=dict(type="str", required=False, default="", no_log=True),
        verify=dict(type="bool", required=False, default=True),
        session_id=dict(type="str", required=True),
        nodes=dict(type="list", elements="dict", required=False, default=[]),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=False)
    try:
        res = execute(module.params)
        module.exit_json(**res)
    except Exception as exc:
        module.fail_json(msg=str(exc))


if __name__ == "__main__":
    main()
