# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: link_condition
short_description: Configure or toggle tc-netem link conditioning
version_added: "2.0.0"
description:
  - Replaces link impairment parameters via HTTP PUT (strictly zeroing omitted fields) or toggles enabled state non-destructively via HTTP PATCH.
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
  toggle_only:
    description: When set, sends HTTP PATCH to toggle C(enabled) without erasing saved impairment values.
    type: bool
    required: false
  condition:
    description: Full NetEm condition mapping sent via HTTP PUT when O(toggle_only) is omitted.
    type: dict
    required: false
"""

EXAMPLES = r"""
- name: Apply 40ms delay on link 2
  pnetlab.core.link_condition:
    url: https://192.168.1.23
    token: "{{ pnetlab_token }}"
    session_id: "1"
    link_id: "2"
    condition:
      enabled: true
      iface: vunl168_0
      delay_ms: 40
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
    sid, lid = params["session_id"], params["link_id"]
    if params.get("toggle_only") is not None:
        return run_module_spec(params, "PATCH", "/api/v2/sessions/%s/links/%s/condition" % (sid, lid), {"enabled": bool(params["toggle_only"])})
    return run_module_spec(params, "PUT", "/api/v2/sessions/%s/links/%s/condition" % (sid, lid), params["condition"])


def main():
    argument_spec = dict(
        url=dict(type="str", required=True),
        token=dict(type="str", required=False, default="", no_log=True),
        verify=dict(type="bool", required=False, default=True),
        session_id=dict(type="str", required=True),
        link_id=dict(type="str", required=True),
        toggle_only=dict(type="bool", required=False),
        condition=dict(type="dict", required=False),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=False)
    try:
        res = execute(module.params)
        module.exit_json(**res)
    except Exception as exc:
        module.fail_json(msg=str(exc))


if __name__ == "__main__":
    main()
