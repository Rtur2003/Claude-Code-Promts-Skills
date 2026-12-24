"""Tests for plugins/apei-infra/skills/plan-risk. Plans are built here; no provider or network is used."""

import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_scripts import ROOT, TempCase, call_main, write


def load(skill, script):
    folder = ROOT / "plugins" / "apei-infra" / "skills" / skill / "scripts"
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location(f"{skill.replace('-', '_')}_{script[:-3]}", folder / script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = load("plan-risk", "read_plan.py")
SECRET = "hunter2" + "-do-not-print"


def change(address, actions, before=None, after=None, **extra):
    kind = address.split("[")[0].split(".")[-2]
    inner = {"actions": actions.split(), "before": before, "after": after, "after_unknown": extra.pop("unknown", {}), "after_sensitive": extra.pop("sensitive", {})}
    for key in ("replace_paths", "importing"):
        if key in extra:
            inner[key] = extra.pop(key)
    return {"address": address, "mode": extra.pop("mode", "managed"), "type": kind, "name": address.split(".")[-1], "change": inner, **extra}


def plan(*changes, **extra):
    return {"format_version": "1.2", "resource_changes": list(changes), **extra}


class PlanCase(TempCase):
    def check(self, data, *args):
        write(self.root, {"plan é 1.json": data if isinstance(data, str) else json.dumps(data)})
        return call_main(tool, self.root / "plan é 1.json", *args)

    def rules(self, data, *args):
        """{(severity, rule, address)}, exit code"""
        code, output = self.check(data, "--format", "json", *args)
        return {(f["severity"], f["rule"], f["path"]) for f in json.loads(output)["findings"]}, code

    def quiet(self, *changes):
        found, code = self.rules(plan(*changes))
        self.assertEqual((found, code), (set(), 0))


class Destruction(PlanCase):
    def test_database_replacement_names_the_attribute(self):
        code, output = self.check(plan(change("module.db.aws_db_instance.main", "delete create", {"skip_final_snapshot": True}, {}, replace_paths=[["db_subnet_group_name"]], action_reason="replace_because_cannot_update")))
        self.assertEqual(code, 1)
        self.assertIn("data-loss", output)
        self.assertIn("`db_subnet_group_name`", output)
        self.assertIn("no copy is kept", output)
        self.assertRegex(output, r"aws_db_instance +- +- +1 +-")

    def test_types_of_other_providers(self):
        for address in ("google_sql_database_instance.a", "azurerm_postgresql_flexible_server.a", "kubernetes_persistent_volume_claim_v1.a", "cloudflare_d1_database.a", "aws_dynamodb_table.a", "azurerm_resource_group.a"):
            self.assertEqual(self.rules(plan(change(address, "delete", {}))), ({("HIGH", "data-loss", address)}, 1))

    def test_stateless_and_kept_resources_are_quiet(self):
        self.quiet(change("aws_lambda_function.a", "delete create", {}, {}), change("aws_db_instance.a", "update", {"instance_class": "a"}, {"instance_class": "b"}),
                   change("aws_db_instance.b", "no-op", {}, {}), change("data.aws_db_instance.c", "read", None, {}, mode="data"), change("aws_db_parameter_group.a", "delete", {}))

    def test_addresses_and_safeguards(self):
        found, code = self.rules(plan(change("aws_eip.a", "create delete", {}, {}), change("aws_s3_bucket_public_access_block.a", "delete", {}), change("aws_db_instance.f", "forget", {})))
        self.assertEqual(found, {("MEDIUM", "destroyed", "aws_eip.a"), ("MEDIUM", "safeguard-removed", "aws_s3_bucket_public_access_block.a"), ("LOW", "left-behind", "aws_db_instance.f")})
        self.assertEqual(code, 0)

    def test_deposed_copy_is_not_data_loss(self):
        self.quiet(change("aws_db_instance.a", "delete", {}, deposed="deadbeef"))

    def test_allow_needs_a_reason_and_an_address_in_the_plan(self):
        data = plan(change('aws_db_instance.a["x=y"]', "delete", {}))
        code, output = self.check(data, "--allow", 'aws_db_instance.a["x=y"]=snapshot restored on Monday', "--allow", "aws_db_instance.zz=not there")
        self.assertEqual(code, 0, output)
        self.assertIn("ALLOWED", output)
        self.assertIn("snapshot restored on Monday", output)
        self.assertIn("aws_db_instance.zz: no such resource", output)
        with self.assertRaises(SystemExit):
            self.check(data, "--allow", "aws_db_instance.a=")

    def test_count_shift_and_rename(self):
        values = {"name": "jobs", "handler": "a.b", "runtime": "python3.13", "memory_size": 128}
        found, _ = self.rules(plan(change("aws_subnet.s[1]", "delete create", {}, {}), change("aws_subnet.s[2]", "delete", {}, action_reason="delete_because_count_index"),
                                   change("aws_lambda_function.old", "delete", values, action_reason="delete_because_no_resource_config"), change("aws_lambda_function.new", "create", None, values)))
        self.assertEqual({(s, r) for s, r, _ in found}, {("MEDIUM", "count-shift"), ("MEDIUM", "rename-without-moved")})
        other = {**values, "name": "mails", "handler": "c.d", "memory_size": 512}
        self.quiet(change("aws_subnet.s[2]", "delete", {}, action_reason="delete_because_count_index"),
                   change("aws_lambda_function.old", "delete", values, action_reason="delete_because_no_resource_config"), change("aws_lambda_function.new", "create", None, other))


class Protection(PlanCase):
    def test_switched_off(self):
        found, code = self.rules(plan(
            change("aws_db_instance.a", "update", {"deletion_protection": True, "backup_retention_period": 7}, {"deletion_protection": False, "backup_retention_period": 0}),
            change("aws_dynamodb_table.t", "update", {"point_in_time_recovery": [{"enabled": True}]}, {"point_in_time_recovery": [{"enabled": False}]}),
            change("aws_s3_bucket_versioning.v", "update", {"versioning_configuration": [{"status": "Enabled"}]}, {"versioning_configuration": [{"status": "Suspended"}]}),
            change("azurerm_storage_account.s", "update", {"min_tls_version": "TLS1_2"}, {"min_tls_version": "TLS1_0"})))
        self.assertEqual(code, 1)
        self.assertEqual({(s, a) for s, _, a in found}, {("MEDIUM", "aws_db_instance.a"), ("HIGH", "aws_db_instance.a"), ("HIGH", "aws_dynamodb_table.t"), ("MEDIUM", "aws_s3_bucket_versioning.v"), ("MEDIUM", "azurerm_storage_account.s")})

    def test_switched_on_or_unrelated_is_quiet(self):
        self.quiet(change("aws_db_instance.a", "update", {"deletion_protection": False, "backup_retention_period": 1, "monitoring": {"enabled": True}}, {"deletion_protection": True, "backup_retention_period": 7, "monitoring": {"enabled": False}}),
                   change("aws_lb_listener_rule.a", "update", {"status": "Enabled"}, {"status": "Disabled"}))


class Exposure(PlanCase):
    def rule(self, port, cidr="0.0.0.0/0", to=None):
        return {"from_port": port, "to_port": to or port, "protocol": "tcp", "cidr_blocks": [cidr], "ipv6_cidr_blocks": []}

    def test_new_world_open_ports(self):
        code, output = self.check(plan(change("aws_security_group.db", "update", {"ingress": [self.rule(443)]}, {"ingress": [self.rule(5432), self.rule(443)]})))
        self.assertEqual(code, 1)
        self.assertIn("port 5432 (PostgreSQL)", output)
        for address, after in {
            "aws_security_group_rule.a": {"type": "ingress", **self.rule(0, "::/0", 65535)},
            "aws_vpc_security_group_ingress_rule.a": {"cidr_ipv4": "0.0.0.0/1", "from_port": 22, "to_port": 22, "ip_protocol": "tcp"},
            "google_compute_firewall.a": {"direction": "INGRESS", "source_ranges": ["0.0.0.0/0"], "allow": [{"protocol": "tcp", "ports": ["20-25"]}]},
            "azurerm_network_security_rule.a": {"access": "Allow", "direction": "Inbound", "protocol": "Tcp", "source_address_prefix": "*", "destination_port_range": "3389"},
        }.items():
            self.assertEqual(self.rules(plan(change(address, "create", None, after))), ({("HIGH", "open-to-internet", address)}, 1))

    def test_ordinary_rules_are_quiet(self):
        self.quiet(change("aws_security_group.web", "create", None, {"ingress": [self.rule(443), self.rule(80), self.rule(5432, "10.0.0.0/8")], "egress": [self.rule(0, to=65535)]}),
                   change("aws_security_group.old", "update", {"ingress": [self.rule(22)], "description": "a"}, {"ingress": [self.rule(22)], "description": "b"}),
                   change("aws_security_group_rule.out", "create", None, {"type": "egress", **self.rule(0, to=65535)}),
                   change("google_compute_firewall.deny", "create", None, {"direction": "INGRESS", "source_ranges": ["0.0.0.0/0"], "allow": [], "deny": [{"protocol": "all"}]}))

    def test_public_storage(self):
        found, _ = self.rules(plan(change("aws_s3_bucket_acl.a", "create", None, {"acl": "public-read"}), change("aws_s3_bucket_acl.b", "create", None, {"acl": "private"}),
                                   change("google_storage_bucket_iam_member.m", "create", None, {"role": "roles/storage.objectViewer", "member": "allUsers"}),
                                   change("google_cloud_run_service_iam_member.m", "create", None, {"role": "roles/run.invoker", "member": "allUsers"}),
                                   change("aws_s3_bucket_public_access_block.p", "update", {"block_public_policy": True}, {"block_public_policy": False})))
        self.assertEqual(found, {("HIGH", "public-storage", "aws_s3_bucket_acl.a"), ("HIGH", "public-access", "google_storage_bucket_iam_member.m"), ("MEDIUM", "public-access", "google_cloud_run_service_iam_member.m"),
                                 ("HIGH", "protection-off", "aws_s3_bucket_public_access_block.p")})


    def test_private_things_that_become_public(self):
        hit = ("MEDIUM", "open-to-internet")
        gateway, nat = {"cidr_block": "0.0.0.0/0", "gateway_id": "igw-1"}, {"cidr_block": "0.0.0.0/0", "nat_gateway_id": "nat-1", "gateway_id": ""}
        for data in (change("aws_subnet.a", "update", {"map_public_ip_on_launch": False}, {"map_public_ip_on_launch": True}),
                     change("aws_route_table.a", "update", {"route": [nat]}, {"route": [gateway]}),
                     change("aws_route.a", "create", None, {"route_table_id": "rtb-1", "destination_cidr_block": "0.0.0.0/0", "gateway_id": "igw-1"}),
                     change("aws_lb.a", "delete create", {"internal": True}, {"internal": False}),
                     change("aws_eks_cluster.a", "update", {"vpc_config": [{"endpoint_public_access": False}]}, {"vpc_config": [{"endpoint_public_access": True}]}),
                     change("google_compute_instance.a", "update", {"network_interface": [{"access_config": []}]}, {"network_interface": [{"access_config": [{"nat_ip": ""}]}]})):
            self.assertIn((*hit, data["address"]), self.rules(plan(data))[0], data["address"])
        new_gateway = change("aws_route.a", "create", None, {"route_table_id": "rtb-1", "destination_cidr_block": "0.0.0.0/0"}, unknown={"gateway_id": True})
        self.assertIn((*hit, "aws_route.a"), self.rules(plan(new_gateway, change("aws_internet_gateway.a", "create", None, {})))[0])

    def test_a_new_or_unchanged_public_network_is_quiet(self):
        self.quiet(change("aws_subnet.new", "create", None, {"map_public_ip_on_launch": True}), change("aws_subnet.a", "update", {"map_public_ip_on_launch": True, "tags": {}}, {"map_public_ip_on_launch": True, "tags": {"a": "b"}}),
                   change("aws_subnet.b", "update", {"map_public_ip_on_launch": True}, {"map_public_ip_on_launch": False}),
                   change("aws_route.new", "create", None, {"destination_cidr_block": "0.0.0.0/0", "gateway_id": "igw-1"}, unknown={"route_table_id": True}),  # the table is new too
                   change("aws_route.nat", "create", None, {"route_table_id": "rtb-1", "destination_cidr_block": "0.0.0.0/0", "nat_gateway_id": "nat-1"}),
                   change("aws_route.vpn", "create", None, {"route_table_id": "rtb-1", "destination_cidr_block": "10.0.0.0/8", "gateway_id": "vgw-1"}),
                   change("some_thing.a", "update", {"internal": True}, {"internal": False}))


class Outputs(PlanCase):
    def one(self, name, after=None, references=(), code=None, **extra):
        root = {"outputs": {name: {"expression": {"references": list(references)}, **(code or {})}}}
        data = plan(output_changes={name: {"actions": ["create"], "after": after, "after_unknown": after is None, "after_sensitive": False, **extra}}, configuration={"root_module": root})
        code, output = self.check(data, "--format", "json")
        if isinstance(after, str):
            self.assertNotIn(after, output)
        return [f["severity"] for f in json.loads(output)["findings"] if f["rule"] == "secret-output"]

    def test_secret_that_is_not_marked(self):
        self.assertEqual(self.one("db_password", SECRET), ["MEDIUM"])
        self.assertEqual(self.one("database_url", "postgres://app:" + SECRET + "@db/x"), ["HIGH"])
        self.assertEqual(self.one("ssh", "-----BEGIN " + "PRIVATE KEY-----"), ["HIGH"])
        self.assertEqual(self.one("generated", references=["random_password.db.result", "random_password.db"]), ["HIGH"])
        self.assertEqual(self.one("greeting", "hello there", before_sensitive=True), ["HIGH"])

    def test_marked_or_only_an_address_is_quiet(self):
        self.assertEqual(self.one("db_password", SECRET, after_sensitive=True), [])
        self.assertEqual(self.one("db_password", code={"sensitive": True}, after_sensitive=None), [])
        self.assertEqual(self.one("db_password", SECRET, actions=["no-op"]), [])
        for name, value in (("db_secret", "arn:aws:secretsmanager:eu-west-1:1:secret:db"), ("token", "https://example.com/token"), ("max_tokens", 4096), ("ssh_public_key", "ssh-ed25519 AAAA"), ("secret_name", "prod/db"),
                            ("api_key", "/prod/api/key"), ("repository_url", "https://example.com:8443/a@b"), ("use_token", "sometimes")):
            self.assertEqual(self.one(name, value), [], name)
        self.assertEqual(self.one("db_secret", references=["aws_secretsmanager_secret.db.arn", "aws_secretsmanager_secret.db"]), [])


class Access(PlanCase):
    def policy(self, **statement):
        return json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", **statement}]})

    def one(self, address, after, before=None):
        found, _ = self.rules(plan(change(address, "update" if before else "create", before, after)))
        return {(s, r) for s, r, _ in found}

    def test_policies(self):
        github = {"Federated": "arn:aws:iam::1:oidc-provider/token.actions.githubusercontent.com"}
        audience = {"StringEquals": {"token.actions.githubusercontent.com:aud": "sts.amazonaws.com"}}
        self.assertEqual(self.one("aws_iam_policy.a", {"policy": self.policy(Action="*", Resource="*")}), {("HIGH", "admin-access")})
        self.assertEqual(self.one("aws_iam_role_policy.a", {"policy": self.policy(Action=["s3:*", "iam:PassRole"], Resource="*")}), {("MEDIUM", "admin-access")})
        self.assertEqual(self.one("aws_iam_role.a", {"assume_role_policy": self.policy(Action="sts:AssumeRoleWithWebIdentity", Principal=github, Condition=audience)}), {("HIGH", "public-access")})
        self.assertEqual(self.one("aws_sqs_queue_policy.a", {"policy": self.policy(Action="sqs:SendMessage", Principal="*", Resource="*")}), {("HIGH", "public-access")})
        self.assertEqual(self.one("aws_iam_role_policy_attachment.a", {"policy_arn": "arn:aws:iam::aws:policy/AdministratorAccess"}), {("HIGH", "admin-access")})
        self.assertEqual(self.one("azurerm_role_assignment.a", {"role_definition_name": "Owner", "scope": "/subscriptions/1"}), {("HIGH", "admin-access")})
        self.assertEqual(self.one("kubernetes_cluster_role_binding_v1.a", {"role_ref": [{"name": "cluster-admin"}]}), {("HIGH", "admin-access")})
        self.assertEqual(self.one("google_project_iam_member.a", {"role": "roles/owner", "member": "user:a@example.com"}), {("HIGH", "admin-access")})

    def test_narrow_or_unchanged_policies_are_quiet(self):
        subject = {"StringLike": {"token.actions.githubusercontent.com:sub": "repo:acme/shop:*"}}
        github = {"Federated": "arn:aws:iam::1:oidc-provider/token.actions.githubusercontent.com"}
        admin = self.policy(Action="*", Resource="*")
        self.assertEqual(self.one("aws_iam_role.a", {"assume_role_policy": self.policy(Action="sts:AssumeRoleWithWebIdentity", Principal=github, Condition=subject)}), set())
        self.assertEqual(self.one("aws_iam_policy.a", {"policy": admin, "description": "b"}, {"policy": admin, "description": "a"}), set())
        self.assertEqual(self.one("aws_iam_policy.a", {"policy": self.policy(Action="s3:*", Resource="arn:aws:s3:::a/*")}), set())
        self.assertEqual(self.one("aws_iam_policy.a", {"policy": json.dumps({"Statement": [{"Effect": "Deny", "Action": "*", "Resource": "*"}]})}), set())
        self.assertEqual(self.one("aws_kms_key.a", {"policy": self.policy(Action="kms:*", Principal={"AWS": "arn:aws:iam::1:root"}, Resource="*")}), set())


class NotChecked(PlanCase):
    def test_unknown_values(self):
        data = plan(change("aws_iam_policy.a", "create", None, {}, unknown={"policy": True}))
        code, output = self.check(data)
        self.assertEqual(code, 2, output)
        self.assertIn("`policy` is known only after apply", output)
        self.assertEqual(self.check(data, "--accept-unknown")[0], 0)

    def test_values_the_code_does_not_set_are_not_missing(self):
        root = {"resources": [{"address": "aws_security_group.a", "expressions": {"name": {"constant_value": "a"}}}]}
        code, output = self.check(plan(change("aws_security_group.a[0]", "create", None, {}, unknown={"ingress": True}), configuration={"root_module": root}))
        self.assertEqual(code, 0, output)

    def test_wrong_inputs(self):
        for text, hint in (('{"@level":"info","type":"version"}\n{"@level":"info"}', "event stream"), ("{", "not valid JSON"), ('{"terraform_version":"1.9","resources":[]}', "a state, not a plan"), ('{"a":1}', "not a plan")):
            code, output = self.check(text)
            self.assertEqual(code, 2)
            self.assertIn(hint, output)
        self.assertEqual(call_main(tool, self.root / "missing.json")[0], 2)
        (self.root / "tfplan").write_bytes(b"PK\x03\x04\0\0")
        self.assertIn("show -json", call_main(tool, self.root / "tfplan")[1])
        self.assertEqual(self.check(plan(errored=True))[0], 2)
        for broken in (["x"], [{"address": "a", "type": ["t"], "change": {"actions": ["create"]}}], [{"address": "a", "type": "t", "change": []}, 5]):
            code, output = self.check(plan(*broken))
            self.assertEqual(code, 2)
            self.assertIn("structure of a plan", output)

    def test_empty_plan_is_clean(self):
        code, output = self.check(plan())
        self.assertEqual(code, 0, output)
        self.assertIn("No changes", output)
        self.assertIn("1 empty plan checked", output)
        self.assertNotIn("1 resource", output)
        only_outputs = {"format_version": "1.2", "output_changes": {"url": {"actions": ["create"], "after": "https://example.com", "after_sensitive": False}}}
        self.assertIn("1 output checked", self.check(only_outputs)[1])

    def test_what_opentofu_writes_differently(self):
        self.assertIn("do not record whether the plan was limited", self.check(plan())[1])
        self.assertNotIn("do not record", self.check(plan(complete=True, applyable=True))[1])
        self.assertEqual(self.check(plan(complete=False))[0], 2)
        code, output = self.check({"meta": {}, "encrypted_data": "AAAA", "encryption_version": "v0"})
        self.assertEqual(code, 2)
        self.assertIn("tofu show -json", output)
        _, output = self.check(plan(change("aws_db_instance.a", "delete", {}, action_reason="delete_because_enabled_false")))
        self.assertIn("`enabled` is now false", output)

    def test_forget_and_create_keeps_the_old_one(self):
        self.assertEqual(self.rules(plan(change("aws_db_instance.a", "forget create", {}, {}))), ({("LOW", "left-behind", "aws_db_instance.a")}, 0))
        self.assertIn("the old one leaves the state", self.check(plan(change("aws_db_instance.a", "create forget", {}, {})))[1])

    def test_actions_are_named(self):
        output = self.check(plan(change("aws_sns_topic.a", "create", None, {}), action_invocations=[{"address": "action.aws_ec2_stop_instance.night", "type": "aws_ec2_stop_instance"}]))[1]
        self.assertIn("action.aws_ec2_stop_instance.night", output)
        self.assertNotIn("ACTIONS", self.check(plan(change("aws_sns_topic.a", "create", None, {})))[1])

    def test_secrets_are_never_printed(self):
        data = plan(change("aws_db_instance.a", "delete create", {"password": SECRET}, {"password": SECRET + "2", "publicly_accessible": True}, sensitive={"password": True}, replace_paths=[["password"]]),
                    change("aws_iam_policy.p", "update", {"policy": "{}"}, {"policy": json.dumps({"Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*", "Sid": SECRET}]})}, sensitive={"policy": True}),
                    resource_drift=[change("aws_db_instance.a", "update", {"password": SECRET}, {"password": "x"})])
        for fmt in ("text", "json", "sarif", "github"):
            self.assertNotIn(SECRET, self.check(data, "--format", fmt)[1])

    def test_drift_moved_and_imported(self):
        _, output = self.check(plan(change("aws_sns_topic.b", "update", {"a": 1}, {"a": 2}, previous_address="aws_sns_topic.a"), change("aws_sns_topic.c", "no-op", {}, {}, importing={"id": "x"}),
                                    resource_drift=[change("aws_sns_topic.b", "update", {"a": 3}, {"a": 1})]))
        self.assertIn("1 moved, 1 imported", output)
        self.assertIn("aws_sns_topic.b: a; this plan changes it again", output)


class OtherTools(PlanCase):
    def change_set(self, **change):
        return {"StackId": "arn:1", "Status": "CREATE_COMPLETE", "Changes": [{"Type": "Resource", "ResourceChange": {"LogicalResourceId": "Db", "ResourceType": "AWS::RDS::DBInstance", "Details": [], **change}}]}

    def test_change_set(self):
        details = [{"Target": {"Attribute": "Properties", "Name": "DBSubnetGroupName", "RequiresRecreation": "Always"}}]
        code, output = self.check(self.change_set(Action="Modify", Replacement="True", Details=details, BeforeContext="{}", AfterContext='{"Properties":{}}'))
        self.assertEqual(code, 1)
        self.assertIn("`DBSubnetGroupName`", output)
        self.assertEqual(self.rules(self.change_set(Action="Modify", Replacement="Conditional", AfterContext='{"Properties":{"A":1}}'))[0], {("MEDIUM", "data-loss", "Db")})
        self.assertEqual(self.rules(self.change_set(Action="Remove", PolicyAction="Retain"))[0], {("LOW", "left-behind", "Db")})
        self.assertEqual(self.rules(self.change_set(Action="Remove", PolicyAction="Delete"))[1], 1)

    def test_change_set_properties(self):
        rule = {"Properties": {"SecurityGroupIngress": [{"CidrIp": "0.0.0.0/0", "FromPort": 22, "ToPort": 22, "IpProtocol": "tcp"}]}}
        data = self.change_set(Action="Add", ResourceType="AWS::EC2::SecurityGroup", AfterContext=json.dumps(rule))
        self.assertEqual(self.rules(data), ({("HIGH", "open-to-internet", "Db")}, 1))
        code, output = self.check(self.change_set(Action="Add", ResourceType="AWS::EC2::SecurityGroup"))
        self.assertEqual(code, 2)
        self.assertIn("--include-property-values", output)
        self.assertEqual(self.check({**self.change_set(Action="Add", ResourceType="AWS::SNS::Topic"), "NextToken": "x"})[0], 2)

    def test_pulumi(self):
        urn = "urn:pulumi:prod::shop::aws:rds/instance:Instance::db"
        steps = [{"op": op, "urn": urn, "oldState": {"inputs": {}}, "newState": {"inputs": {}}, "replaceReasons": ["dbSubnetGroupName"]} for op in ("create-replacement", "replace", "delete-replaced")]
        group = {"op": "create", "urn": "urn:pulumi:prod::shop::aws:ec2/securityGroup:SecurityGroup::sg", "newState": {"inputs": {"ingress": [{"cidrBlocks": ["0.0.0.0/0"], "fromPort": 6379, "toPort": 6379, "protocol": "tcp"}]}}}
        code, output = self.check({"steps": [*steps, group, {"op": "same", "urn": urn.replace("::db", "::other")}]})
        self.assertEqual(code, 1)
        self.assertEqual(output.count("[data-loss]"), 1, output)
        self.assertIn("db_subnet_group_name", output)
        self.assertIn("port 6379 (Redis)", output)
        unknown = {"op": "create", "urn": "urn:pulumi:prod::shop::aws:iam/policy:Policy::p", "newState": {"inputs": {"policy": tool.PULUMI_UNKNOWN}}}
        self.assertEqual(self.check({"steps": [unknown]})[0], 2)


if __name__ == "__main__":
    unittest.main()
