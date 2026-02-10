import seedops_cli


def test_parse_yaml_accepts_json_and_yaml():
    assert seedops_cli._parse_yaml('{"asn":[150]}') == {"asn": [150]}
    assert seedops_cli._parse_yaml("role: [Router, BorderRouter]") == {"role": ["Router", "BorderRouter"]}


def test_build_parser_parses_selector_and_command():
    p = seedops_cli.build_parser()
    args = p.parse_args(
        [
            "ops",
            "exec",
            "--workspace-id",
            "ws1",
            "--selector",
            "asn: [150]",
            "--command",
            "ip route",
        ]
    )
    assert args.workspace_id == "ws1"
    assert args.selector == {"asn": [150]}
    assert args.command == "ip route"

