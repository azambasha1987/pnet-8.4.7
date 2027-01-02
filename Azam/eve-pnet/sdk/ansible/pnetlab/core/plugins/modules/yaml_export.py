# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: yaml_export
short_description: Export a PNetLab lab in YAML or XML format
version_added: "2.0.0"
description:
  - Calls C(GET /api/v2/labs/{lab_id}/export) to download a lab as PNet YAML, CML YAML, Containerlab YAML, or UNL XML.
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
  lab_id:
    description: Lab UUID or identifier to export.
    type: str
    required: true
  format:
    description: Output topology format.
    type: str
    required: false
    default: pnet-yaml
    choices:
      - pnet-yaml
      - cml-yaml
      - clab-yaml
      - unl
"""

EXAMPLES = r"""
- name: Export lab as CML YAML
  pnetlab.core.yaml_export:
    url: https://192.168.1.23
    token: "{{ pnetlab_token }}"
    lab_id: 12345678-1234-1234-1234-1234567890ab
    format: cml-yaml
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

import urllib.parse

try:
    from ansible.module_utils.basic import AnsibleModule
except ImportError:
    AnsibleModule = None

try:
    from ansible_collections.pnetlab.core.plugins.module_utils.runner import run_module_spec
except ImportError:
    from ..module_utils.runner import run_module_spec


def execute(params):
    fmt = params.get("format", "pnet-yaml")
    return run_module_spec(
        params,
        "GET",
        "/api/v2/labs/%s/export?format=%s"
        % (urllib.parse.quote(str(params["lab_id"]), safe=""), urllib.parse.quote(str(fmt), safe="")),
        expect_json=False,
    )


def main():
    argument_spec = dict(
        url=dict(type="str", required=True),
        token=dict(type="str", required=False, default="", no_log=True),
        verify=dict(type="bool", required=False, default=True),
        lab_id=dict(type="str", required=True),
        format=dict(type="str", required=False, default="pnet-yaml", choices=["pnet-yaml", "cml-yaml", "clab-yaml", "unl"]),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=False)
    try:
        res = execute(module.params)
        module.exit_json(**res)
    except Exception as exc:
        module.fail_json(msg=str(exc))


if __name__ == "__main__":
    main()
