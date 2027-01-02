# Copyright (c) 2026 PNetLab eve-pnet Team
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
---
module: cli_command
short_description: Run CLI commands on a PNetLab node via API v2
version_added: "2.0.0"
description:
  - Executes one or more CLI commands on a running node through C(/api/v2/sessions/{sid}/nodes/{nid}/cli).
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
    description: Target node ID inside the session.
    type: str
    required: true
  commands:
    description: List of CLI commands to execute.
    type: list
    elements: str
    required: true
  vendor:
    description: CLI vendor driver profile name or C(auto).
    type: str
    required: false
    default: auto
  async_mode:
    description: Submit command as an asynchronous HTTP 202 background job.
    type: bool
    required: false
    default: false
    aliases:
      - async
"""

EXAMPLES = r"""
- name: Show version on node 1
  pnetlab.core.cli_command:
    url: https://192.168.1.23
    token: "{{ pnetlab_token }}"
    session_id: "1"
    node_id: "1"
    commands:
      - show version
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
    run_async = bool(params.get("async_mode", params.get("async", False)))
    driver = params.get("driver") or params.get("vendor", "auto")
    payload = {
        "commands": params["commands"],
        "driver": driver,
        "mode": params.get("mode", "exec"),
        "parse": params.get("parse", "none"),
        "async": run_async,
    }
    return run_module_spec(
        params,
        "POST",
        "/api/v2/sessions/%s/nodes/%s/cli"
        % (urllib.parse.quote(str(params["session_id"]), safe=""), urllib.parse.quote(str(params["node_id"]), safe="")),
        payload,
    )


def main():
    argument_spec = dict(
        url=dict(type="str", required=True),
        token=dict(type="str", required=False, default="", no_log=True),
        verify=dict(type="bool", required=False, default=True),
        session_id=dict(type="str", required=True),
        node_id=dict(type="str", required=True),
        commands=dict(type="list", elements="str", required=True),
        vendor=dict(type="str", required=False, default="auto", aliases=["driver"]),
        mode=dict(type="str", required=False, default="exec"),
        parse=dict(type="str", required=False, default="none"),
        async_mode=dict(type="bool", required=False, default=False, aliases=["async"]),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=False)
    try:
        res = execute(module.params)
        module.exit_json(**res)
    except Exception as exc:
        module.fail_json(msg=str(exc))


if __name__ == "__main__":
    main()
