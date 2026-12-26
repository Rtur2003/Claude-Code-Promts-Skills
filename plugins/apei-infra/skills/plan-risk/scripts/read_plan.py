#!/usr/bin/env python3
"""Reads an infrastructure plan and lists what it would destroy, open to the internet, or stop protecting.

    terraform show -json tfplan | read_plan.py          Terraform and OpenTofu (tofu show -json)
    read_plan.py plan.json changeset.json               files, several at once
    aws cloudformation describe-change-set --include-property-values ... > changeset.json
    pulumi preview --json > preview.json
    read_plan.py plan.json --allow 'aws_db_instance.old=replaced by aurora, snapshot taken'

Offline. Property values are never printed, because these files hold secrets in plain text. Exit code:
0 = no HIGH finding, 1 = HIGH finding, 2 = something could not be judged from the plan. Standard library only.
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
import apei_report

PULUMI_UNKNOWN = "04da6b54-80e4-46f7-96ec-b56ff0331ba9"  # computedValuePlaceholder in pulumi/pkg/resource/stack/deployment.go
UNKNOWN = object()

# What is gone when the resource is destroyed. Types are Terraform names; the others are mapped to them.
DATA = {name: what for what, names in {
    "the database": """aws_db_instance aws_rds_cluster aws_rds_global_cluster aws_dynamodb_table aws_dynamodb_global_table aws_redshift_cluster aws_redshiftserverless_namespace
        aws_docdb_cluster aws_docdbelastic_cluster aws_neptune_cluster aws_memorydb_cluster aws_keyspaces_table aws_keyspaces_keyspace aws_timestreamwrite_database aws_timestreamwrite_table
        aws_qldb_ledger aws_lightsail_database aws_dsql_cluster
        google_sql_database_instance google_sql_database google_bigtable_instance google_bigtable_table google_spanner_instance google_spanner_database google_firestore_database google_alloydb_cluster
        google_bigquery_dataset google_bigquery_table
        azurerm_mssql_server azurerm_mssql_database azurerm_mssql_managed_instance azurerm_mssql_managed_database azurerm_sql_server azurerm_sql_database azurerm_postgresql_server azurerm_postgresql_database
        azurerm_postgresql_flexible_server azurerm_postgresql_flexible_server_database azurerm_mysql_server azurerm_mysql_database azurerm_mysql_flexible_server azurerm_mysql_flexible_database azurerm_mariadb_server
        azurerm_cosmosdb_account azurerm_cosmosdb_sql_database azurerm_cosmosdb_sql_container azurerm_cosmosdb_mongo_database azurerm_cosmosdb_mongo_collection azurerm_cosmosdb_table azurerm_cosmosdb_cassandra_keyspace
        azurerm_kusto_cluster azurerm_kusto_database azurerm_synapse_sql_pool
        cloudflare_d1_database digitalocean_database_cluster digitalocean_database_db mongodbatlas_cluster mongodbatlas_advanced_cluster mongodbatlas_serverless_instance mongodbatlas_flex_cluster
        neon_project neon_branch neon_database supabase_project planetscale_database scaleway_rdb_instance snowflake_database snowflake_schema snowflake_table databricks_catalog databricks_schema databricks_sql_table
        postgresql_database postgresql_schema mysql_database clickhouse_service cockroach_cluster heroku_addon oci_database_autonomous_database oci_database_db_system influxdb_bucket""",
    "the files in it": """aws_s3_bucket aws_s3_directory_bucket aws_s3tables_table_bucket aws_s3tables_table aws_efs_file_system aws_fsx_lustre_file_system aws_fsx_ontap_file_system aws_fsx_ontap_volume aws_fsx_openzfs_file_system
        aws_fsx_openzfs_volume aws_fsx_windows_file_system aws_ebs_volume aws_glacier_vault aws_backup_vault aws_ebs_snapshot aws_db_snapshot aws_ami
        google_storage_bucket google_compute_disk google_compute_region_disk google_filestore_instance google_compute_snapshot
        azurerm_storage_account azurerm_storage_container azurerm_storage_share azurerm_storage_table azurerm_storage_data_lake_gen2_filesystem azurerm_managed_disk azurerm_netapp_volume azurerm_recovery_services_vault
        kubernetes_persistent_volume_claim kubernetes_persistent_volume cloudflare_r2_bucket digitalocean_volume digitalocean_spaces_bucket hcloud_volume linode_volume scaleway_object_bucket openstack_blockstorage_volume_v3 oci_objectstorage_bucket oci_core_volume""",
    "the messages in it": """aws_sqs_queue aws_kinesis_stream aws_msk_cluster aws_msk_serverless_cluster aws_mq_broker google_pubsub_topic google_pubsub_subscription azurerm_eventhub azurerm_eventhub_namespace azurerm_servicebus_namespace
        azurerm_servicebus_queue azurerm_servicebus_topic azurerm_storage_queue confluent_kafka_topic confluent_kafka_cluster kafka_topic cloudflare_queue""",
    "the cached or indexed data": """aws_elasticache_cluster aws_elasticache_replication_group aws_elasticache_serverless_cache aws_opensearch_domain aws_elasticsearch_domain aws_opensearchserverless_collection google_redis_instance google_redis_cluster
        google_memcache_instance azurerm_redis_cache azurerm_managed_redis azurerm_search_service ec_deployment cloudflare_workers_kv_namespace cloudflare_vectorize_index upstash_redis_database""",
    "the key, and everything it encrypts": "aws_kms_key google_kms_crypto_key azurerm_key_vault azurerm_key_vault_key",
    "the secret": "aws_secretsmanager_secret google_secret_manager_secret azurerm_key_vault_secret vault_mount",
    "the user accounts": "aws_cognito_user_pool azuread_application auth0_connection google_identity_platform_tenant",
    "everything inside it": "azurerm_resource_group google_project kubernetes_namespace github_repository digitalocean_project gitlab_project aws_organizations_account azurerm_subscription",
    "the images and packages in it": "aws_ecr_repository google_artifact_registry_repository azurerm_container_registry aws_codeartifact_repository",
}.items() for name in names.split()}

# No data store, but something others point at, or a local disk.
IDENTITY = {name: what for what, names in {
    "its name servers change, and the domain stops resolving until the registrar is updated": "aws_route53_zone google_dns_managed_zone azurerm_dns_zone cloudflare_zone digitalocean_domain",
    "its IP address is given back and cannot be recovered": "aws_eip google_compute_address google_compute_global_address azurerm_public_ip digitalocean_reserved_ip digitalocean_floating_ip hcloud_primary_ip hcloud_floating_ip",
    "the machine and its local disk are gone": """aws_instance aws_spot_instance_request google_compute_instance azurerm_linux_virtual_machine azurerm_windows_virtual_machine azurerm_virtual_machine digitalocean_droplet hcloud_server linode_instance
        openstack_compute_instance_v2 vsphere_virtual_machine proxmox_vm_qemu proxmox_virtual_environment_vm oci_core_instance""",
    "every workload in the cluster stops": "aws_eks_cluster google_container_cluster azurerm_kubernetes_cluster digitalocean_kubernetes_cluster scaleway_k8s_cluster linode_lke_cluster",
    "its history is deleted": "aws_cloudwatch_log_group azurerm_log_analytics_workspace google_logging_project_bucket_config",
    "a new value is generated for everything that uses it": "random_password random_id random_string random_uuid tls_private_key aws_key_pair aws_iam_access_key google_service_account_key",
    "everything attached to it is replaced or cut off": "aws_vpc google_compute_network azurerm_virtual_network",
    "the release and what it created are removed": "helm_release kubernetes_stateful_set",
}.items() for name in names.split()}

# Deleting one of these takes away a safeguard.
SAFEGUARDS = {name: what for what, names in {
    "public access is no longer blocked": "aws_s3_bucket_public_access_block aws_s3_account_public_access_block",
    "old versions are no longer kept": "aws_s3_bucket_versioning",
    "the audit log stops": "aws_cloudtrail aws_flow_log aws_config_configuration_recorder google_logging_project_sink google_logging_organization_sink azurerm_monitor_diagnostic_setting aws_s3_bucket_logging",
    "threat detection stops": "aws_guardduty_detector aws_securityhub_account google_scc_source azurerm_security_center_subscription_pricing",
    "backups stop": "aws_backup_plan aws_backup_selection azurerm_backup_policy_vm azurerm_backup_protected_vm google_compute_resource_policy aws_dlm_lifecycle_policy",
    "the web firewall no longer filters": "aws_wafv2_web_acl aws_wafv2_web_acl_association google_compute_security_policy azurerm_web_application_firewall_policy cloudflare_ruleset",
    "the lock against deletion is gone": "azurerm_management_lock google_resource_manager_lien",
    "traffic between pods is no longer restricted": "kubernetes_network_policy",
    "the encryption policy is gone": "aws_s3_bucket_policy",
}.items() for name in names.split() if name != "aws_s3_bucket_policy"}

CFN = {f"AWS::{k}": v for k, v in {
    "RDS::DBInstance": "aws_db_instance", "RDS::DBCluster": "aws_rds_cluster", "RDS::GlobalCluster": "aws_rds_global_cluster", "DynamoDB::Table": "aws_dynamodb_table", "DynamoDB::GlobalTable": "aws_dynamodb_table",
    "Redshift::Cluster": "aws_redshift_cluster", "RedshiftServerless::Namespace": "aws_redshiftserverless_namespace", "DocDB::DBCluster": "aws_docdb_cluster", "Neptune::DBCluster": "aws_neptune_cluster",
    "MemoryDB::Cluster": "aws_memorydb_cluster", "Cassandra::Table": "aws_keyspaces_table", "Timestream::Table": "aws_timestreamwrite_table", "DSQL::Cluster": "aws_dsql_cluster",
    "S3::Bucket": "aws_s3_bucket", "EFS::FileSystem": "aws_efs_file_system", "FSx::FileSystem": "aws_fsx_lustre_file_system", "EC2::Volume": "aws_ebs_volume", "Backup::BackupVault": "aws_backup_vault",
    "SQS::Queue": "aws_sqs_queue", "Kinesis::Stream": "aws_kinesis_stream", "MSK::Cluster": "aws_msk_cluster", "MSK::ServerlessCluster": "aws_msk_serverless_cluster", "AmazonMQ::Broker": "aws_mq_broker",
    "ElastiCache::CacheCluster": "aws_elasticache_cluster", "ElastiCache::ReplicationGroup": "aws_elasticache_replication_group", "ElastiCache::ServerlessCache": "aws_elasticache_serverless_cache",
    "OpenSearchService::Domain": "aws_opensearch_domain", "Elasticsearch::Domain": "aws_elasticsearch_domain", "KMS::Key": "aws_kms_key", "SecretsManager::Secret": "aws_secretsmanager_secret",
    "Cognito::UserPool": "aws_cognito_user_pool", "ECR::Repository": "aws_ecr_repository", "Route53::HostedZone": "aws_route53_zone", "EC2::EIP": "aws_eip", "EC2::Instance": "aws_instance", "EKS::Cluster": "aws_eks_cluster",
    "Logs::LogGroup": "aws_cloudwatch_log_group", "EC2::VPC": "aws_vpc", "EC2::SecurityGroup": "aws_security_group", "EC2::SecurityGroupIngress": "aws_vpc_security_group_ingress_rule", "IAM::Role": "aws_iam_role",
    "IAM::Policy": "aws_iam_policy", "IAM::ManagedPolicy": "aws_iam_policy", "IAM::User": "aws_iam_user", "IAM::Group": "aws_iam_group", "S3::BucketPolicy": "aws_s3_bucket_policy", "SQS::QueuePolicy": "aws_sqs_queue_policy",
    "SNS::TopicPolicy": "aws_sns_topic_policy", "CloudTrail::Trail": "aws_cloudtrail", "EC2::FlowLog": "aws_flow_log", "GuardDuty::Detector": "aws_guardduty_detector", "Backup::BackupPlan": "aws_backup_plan",
    "WAFv2::WebACL": "aws_wafv2_web_acl", "WAFv2::WebACLAssociation": "aws_wafv2_web_acl_association", "Lambda::Permission": "aws_lambda_permission",
}.items()}
PULUMI = {"aws_rds_instance": "aws_db_instance", "aws_ec2_security_group": "aws_security_group", "aws_ec2_security_group_rule": "aws_security_group_rule", "aws_vpc_security_group_ingress_rule": "aws_vpc_security_group_ingress_rule",
          "aws_ec2_instance": "aws_instance", "aws_ec2_eip": "aws_eip", "aws_ec2_vpc": "aws_vpc", "aws_cloudtrail_trail": "aws_cloudtrail", "aws_ec2_flow_log": "aws_flow_log", "azurerm_core_resource_group": "azurerm_resource_group",
          "azurerm_storage_account": "azurerm_storage_account", "google_organizations_project": "google_project", "google_projects_iam_member": "google_project_iam_member", "google_projects_iam_binding": "google_project_iam_binding"}

OFF = {  # attribute: (severity, what turning it off means). Compared as true -> false.
    "deletion_protection": ("MEDIUM", "a later plan can destroy it"), "deletion_protection_enabled": ("MEDIUM", "a later plan can destroy it"), "enable_deletion_protection": ("MEDIUM", "a later plan can destroy it"),
    "disable_api_termination": ("MEDIUM", "a later plan can destroy it"), "termination_protection": ("MEDIUM", "a later plan can destroy it"), "purge_protection_enabled": ("MEDIUM", "deleted keys can be purged at once"),
    "storage_encrypted": ("HIGH", "data is stored unencrypted"), "encrypted": ("HIGH", "data is stored unencrypted"), "at_rest_encryption_enabled": ("HIGH", "data is stored unencrypted"),
    "transit_encryption_enabled": ("HIGH", "traffic is no longer encrypted"), "require_ssl": ("HIGH", "unencrypted connections are accepted"), "ssl_enforcement_enabled": ("HIGH", "unencrypted connections are accepted"),
    "https_only": ("MEDIUM", "plain HTTP is accepted"), "https_traffic_only_enabled": ("HIGH", "plain HTTP is accepted"), "enable_https_traffic_only": ("HIGH", "plain HTTP is accepted"),
    "enable_key_rotation": ("MEDIUM", "the key is no longer rotated"), "enable_logging": ("HIGH", "the audit log stops"), "is_multi_region_trail": ("MEDIUM", "other regions are no longer logged"),
    "point_in_time_recovery_enabled": ("HIGH", "point-in-time restore is gone"), "multi_az": ("MEDIUM", "a zone failure stops the database"), "versioning_enabled": ("MEDIUM", "overwritten objects cannot be restored"),
    "block_public_acls": ("HIGH", "public ACLs are accepted"), "block_public_policy": ("HIGH", "a public bucket policy is accepted"), "ignore_public_acls": ("HIGH", "existing public ACLs take effect"),
    "restrict_public_buckets": ("HIGH", "a public policy takes effect"), "uniform_bucket_level_access": ("MEDIUM", "object ACLs count again"), "enable_purge_protection": ("MEDIUM", "deleted keys can be purged at once"),
    "shielded_nodes": ("MEDIUM", "nodes are no longer verified"),
}
ON = {  # compared as false -> true
    "skip_final_snapshot": ("MEDIUM", "destroying it leaves no last copy"), "force_destroy": ("MEDIUM", "it can be destroyed together with its content"), "force_delete": ("MEDIUM", "it can be destroyed together with its content"),
    "publicly_accessible": ("HIGH", "it gets a public address; only its firewall stands before it"), "allow_blob_public_access": ("MEDIUM", "containers can be made public"),
    "allow_nested_items_to_be_public": ("MEDIUM", "containers can be made public"), "public_network_access_enabled": ("MEDIUM", "it is reachable from public networks"),
}
GETS_PUBLIC = {  # attribute: ((before, after), what it means)
    "map_public_ip_on_launch": ((False, True), "the subnet becomes public, because every machine started in it gets a public address"),
    "associate_public_ip_address": ((False, True), "the machine gets a public address, and only its security group stands before it"),
    "assign_public_ip": ((False, True), "the tasks get public addresses, and only their security group stands before them"),
    "internal": ((True, False), "the load balancer becomes reachable from the internet"),
    "endpoint_public_access": ((False, True), "the API of the cluster becomes reachable from the internet"),
    "private_cluster_enabled": ((True, False), "the API of the cluster becomes reachable from the internet"),
    "enable_private_endpoint": ((True, False), "the API of the cluster becomes reachable from the internet"),
    "enable_private_nodes": ((True, False), "the nodes get public addresses"),
}
SECRET_NAME = re.compile(r"(?i)(?:^|_|-)(?:passwords?|passwd|secrets?|private_?key(?:_pem|_openssh)?|api_?keys?|access_?tokens?|auth_?tokens?|tokens?|secret_?(?:access_?)?keys?|credentials?|connection_?strings?|kube_?config(?:_raw)?|account_?keys?|master_?keys?)(?:_(?:plain|plaintext|raw|value|base64|b64))?$")
NO_SECRET = re.compile(r"(?i)(?:^|_|-)(?:has|is|use|enable|public)(?:_|-)")
POINTER = re.compile(r"(?:arn:|projects/|/subscriptions/|https?://[^@\s]*$|/[\w./-]+$|vault:|\$\{|\*+$|<.*>$|(?:true|false|null)$)")
CREDENTIAL_VALUE = re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|\b[a-z][a-z0-9+.-]*://[^/\s:@]*:(?!\*+@|<|\$)[^/\s@]{3,}@|\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{36}\b|\bgithub_pat_\w{50,}|\bAccountKey=[A-Za-z0-9+/]{40,}|\bxox[abp]-[\w-]{20,}|\bsk_live_\w{20,}")
SECRET_ATTRIBUTE = re.compile(r"(?:random_password\.\w+(?:\[[^\]]*\])?\.result|tls_private_key\.\w+(?:\[[^\]]*\])?\.private_key_\w+|aws_iam_access_key\.\w+(?:\[[^\]]*\])?\.(?:secret|ses_smtp_password_v4)|google_service_account_key\.\w+(?:\[[^\]]*\])?\.private_key"
                              r"|\w*secret_version\.\w+(?:\[[^\]]*\])?\.(?:secret_string|secret_data)|\w+\.\w+(?:\[[^\]]*\])?\.(?:master_password|admin_password|administrator_login_password|primary_access_key|primary_connection_string|kube_config_raw))$")
SHOWN = ". Everyone who can read the plan or the CI log sees it, and it stays in the log. Add `sensitive = true`, or do not output it, and change the secret if this was applied before."
RISKY_PORTS = {22: "SSH", 23: "Telnet", 135: "RPC", 139: "SMB", 445: "SMB", 1433: "SQL Server", 1521: "Oracle", 2375: "Docker", 2376: "Docker", 2379: "etcd", 3306: "MySQL", 3389: "RDP", 5432: "PostgreSQL", 5601: "Kibana",
               5900: "VNC", 5984: "CouchDB", 5985: "WinRM", 5986: "WinRM", 6379: "Redis", 6443: "Kubernetes API", 7001: "Cassandra", 8086: "InfluxDB", 9042: "Cassandra", 9092: "Kafka", 9200: "Elasticsearch", 10250: "kubelet",
               11211: "Memcached", 27017: "MongoDB"}
WEB = {80, 443}
ADMIN_POLICIES = re.compile(r":policy/(?:[\w/-]*/)?(AdministratorAccess|PowerUserAccess|IAMFullAccess)$")
GCP_ROLES = {"roles/owner": "HIGH", "roles/editor": "HIGH", "roles/iam.securityAdmin": "HIGH", "roles/resourcemanager.projectIamAdmin": "HIGH", "roles/resourcemanager.organizationAdmin": "HIGH",
             "roles/iam.serviceAccountTokenCreator": "MEDIUM", "roles/iam.serviceAccountKeyAdmin": "MEDIUM", "roles/iam.serviceAccountUser": "MEDIUM", "roles/storage.admin": "MEDIUM"}
AZURE_ROLES = {"Owner": "HIGH", "User Access Administrator": "HIGH", "Role Based Access Control Administrator": "HIGH", "Contributor": "MEDIUM", "Key Vault Administrator": "MEDIUM"}
POLICY_KEYS = {"policy", "assume_role_policy", "policy_document", "assume_role_policy_document", "inline_policy", "policies", "access_policy", "policy_text"}


class Change:
    """One planned change. `kind` is the type as the tool names it, `type` the Terraform name used by the rules."""

    def __init__(self, address, kind, action, before=None, after=None, type_=None, unknown=None, sensitive=None, forced=(), reason="", kept=False, note="", previous=""):
        self.address, self.kind, self.type, self.action = address, kind, type_ or canonical(kind), action
        self.before = before if isinstance(before, dict) else {}
        self.after = after if isinstance(after, dict) else {}
        self.unknown, self.sensitive = unknown, sensitive
        self.forced, self.reason, self.kept, self.note, self.previous = list(forced), reason, kept, note, previous
        self.blind = False  # the tool gave no property values
        self.written = None  # attributes set in the code, when the plan says so
        self.abandoned = action == "forget"  # the object leaves the state and keeps running


def canonical(kind):
    return re.sub(r"_v\d(?:alpha|beta)?\d*$", "", kind) if kind.startswith("kubernetes_") else kind


def snake(name):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    return re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name).lower()


def snaked(value):
    """The same structure with snake_case keys, except inside IAM documents, whose keys have a meaning."""
    if isinstance(value, dict):
        return {k if k in ("Statement", "Version") else snake(k): v if k == "Statement" else snaked(v) for k, v in value.items()}
    return [snaked(v) for v in value] if isinstance(value, list) else value


def flagged(mask, *path):
    """Whether a value, or anything around it, is marked in an after_unknown or after_sensitive structure."""
    for part in path:
        if mask is True:
            return True
        if isinstance(mask, dict):
            mask = mask.get(part)
        elif isinstance(mask, list) and isinstance(part, int) and part < len(mask):
            mask = mask[part]
        else:
            return False
    return any_true(mask)


def any_true(mask):
    if isinstance(mask, dict):
        return any(any_true(v) for v in mask.values())
    if isinstance(mask, list):
        return any(any_true(v) for v in mask)
    return mask is True


def items(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def holds_unknown(value):
    if isinstance(value, dict):
        return any(holds_unknown(v) for v in value.values())
    if isinstance(value, list):
        return any(holds_unknown(v) for v in value)
    return isinstance(value, str) and PULUMI_UNKNOWN in value


# ---- readers

def read_terraform(data, report, name):
    """https://opentofu.org/docs/internals/json-format/ ; Terraform documents the same structure."""
    changes, moved, imported, forgotten = [], 0, 0, 0
    version = str(data.get("format_version", ""))
    if not re.match(r"(?:0|1)\.", version):
        report.skip(name, f"plan format version {version or 'missing'} is not known")
        return None
    if data.get("errored"):
        report.skip(name, "the plan failed (`errored`), so it does not list everything")
    if data.get("complete") is False or data.get("deferred_changes") or data.get("deferred_action_invocations"):
        report.skip(name, "the plan is partial: it was limited with -target or -exclude, or some changes were deferred")
    elif "complete" not in data:
        report.note(f"{name}: written by OpenTofu or an older Terraform, which do not record whether the plan was limited with -target or -exclude. Ask how it was made.")
    run = [str(a.get("address") or a.get("type")) for a in data.get("action_invocations") or []]
    if run:
        report.note(f"ACTIONS in {name}: the apply also runs {len(run)} action(s) that no resource shows and nobody can take back: {', '.join(dict.fromkeys(run[:8]))}" + (", ..." if len(run) > 8 else ""))
    written = {}
    configured((data.get("configuration") or {}).get("root_module"), "", written)
    for entry in data["resource_changes"]:
        change = entry.get("change") or {}
        actions = change.get("actions") or []
        if entry.get("mode") == "data" or actions in (["read"], []):
            continue
        moved += bool(entry.get("previous_address"))
        imported += bool(change.get("importing"))
        action = "replace" if "delete" in actions and "create" in actions else "create" if "create" in actions else actions[0].replace("no-op", "keep")
        forgotten += "forget" in actions
        address = address_of(entry) + (f" (deposed {entry['deposed']})" if entry.get("deposed") else "")
        forced = [".".join(map(str, path)) for path in change.get("replace_paths") or []]
        changes.append(Change(address, entry["type"], action, change.get("before"), change.get("after"), unknown=change.get("after_unknown"), sensitive=change.get("after_sensitive"),
                              forced=dict.fromkeys(re.sub(r"\.\d+(?=\.|$)", "", p) for p in forced), reason=entry.get("action_reason") or "", previous=entry.get("previous_address") or ""))
        changes[-1].written = written.get(re.sub(r"\[[^\]]*\]", "", address_of(entry)))
        changes[-1].abandoned = "forget" in actions
        if entry.get("deposed"):
            changes[-1].type = "deposed"  # the old copy of a create-before-destroy replacement
    drift = []
    for entry in data.get("resource_drift") or []:
        change = entry.get("change") or {}
        if entry.get("mode") != "data" and change.get("actions") not in (["no-op"], ["read"], []):
            keys = changed_keys(change.get("before"), change.get("after"))
            if keys:
                drift.append((address_of(entry), "deleted outside the code" if change.get("actions") == ["delete"] else ", ".join(keys[:5])))
    if moved or imported or forgotten:
        report.note(f"{name}: {moved} moved, {imported} imported, {forgotten} dropped from the state without being destroyed")
    if drift:
        planned = {c.address for c in changes if c.action not in ("keep", "forget")}
        report.note(f"DRIFT in {name}: {len(drift)} resource(s) were changed outside the code since the last apply")
        for address, what in drift[:15]:
            report.note(f"  {address}: {what}" + ("; this plan changes it again, so check that a manual fix is not undone" if address in planned else ""))
        if len(drift) > 15:
            report.note(f"  ... and {len(drift) - 15} more")
    return changes


def address_of(entry):
    return entry.get("address") or ".".join(filter(None, [entry.get("module_address"), entry.get("type"), entry.get("name")]))


def configured(module, prefix, found):
    """{address without indexes: attributes written in the code}. The others are computed by the provider."""
    if not isinstance(module, dict):
        return
    for item in module.get("resources") or []:
        found[prefix + str(item.get("address"))] = set(item.get("expressions") or {})
    for name, call in (module.get("module_calls") or {}).items():
        configured((call or {}).get("module"), f"{prefix}module.{name}.", found)


def changed_keys(before, after):
    before, after = before if isinstance(before, dict) else {}, after if isinstance(after, dict) else {}
    return sorted(k for k in {*before, *after} if before.get(k) != after.get(k))


def read_change_set(data, report, name):
    """https://docs.aws.amazon.com/AWSCloudFormation/latest/APIReference/API_ResourceChange.html"""
    if data.get("Status") not in (None, "CREATE_COMPLETE"):
        report.skip(name, f"the change set has the status {data.get('Status')}")
    if data.get("NextToken"):
        report.skip(name, "only the first page of changes (NextToken is set); run the AWS CLI without --no-paginate")
    changes = []
    for entry in data["Changes"] or []:
        item = entry.get("ResourceChange") or {}
        action, replacement, policy = item.get("Action"), str(item.get("Replacement")), item.get("PolicyAction") or ""
        address, kind = item.get("LogicalResourceId", "?"), item.get("ResourceType", "?")
        if kind == "AWS::CloudFormation::Stack" and action == "Modify":
            report.skip(f"{name}: {address}", "a nested stack; its changes are in its own change set (create it with --include-nested-stacks and describe each one)")
        kept = policy in ("Retain", "ReplaceAndRetain")
        details = [d.get("Target") or {} for d in item.get("Details") or []]
        forced = [t.get("Name") for t in details if t.get("RequiresRecreation") in ("Always", "Conditionally") and t.get("Name")]
        done = {"Add": "create", "Remove": "forget" if kept else "delete", "Modify": "replace" if replacement in ("True", "Conditional") else "update", "Import": "create", "SyncWithActual": "keep"}.get(action)
        if done is None:
            report.skip(f"{name}: {address}", f"CloudFormation cannot tell the action yet ({action})")
            continue
        notes = [n for n in ("CloudFormation takes a snapshot first" if "Snapshot" in policy else "", "CloudFormation is not sure that it has to be replaced" if replacement == "Conditional" else "") if n]
        contexts = [context(item.get(k)) for k in ("BeforeContext", "AfterContext")]
        change = Change(address, kind, done, contexts[0], contexts[1], CFN.get(kind, snake(kind.replace("::", "_"))), forced=dict.fromkeys(forced), kept=kept, note="; ".join(notes))
        change.blind = done in ("create", "update", "replace") and not contexts[1]
        changes.append(change)
    return changes


def context(text):
    try:
        data = json.loads(text) if text else {}
    except (ValueError, RecursionError):
        return {}
    return snaked(data.get("Properties") or {}) if isinstance(data, dict) else {}


def read_pulumi(data, report, name):
    """PreviewDigest in https://github.com/pulumi/pulumi/blob/master/pkg/display/json.go"""
    changes, seen = [], {}
    for step in data["steps"] or []:
        op, urn = step.get("op"), step.get("urn", "")
        parts = urn.split("::")
        token, label = parts[-2].split("$")[-1] if len(parts) > 3 else "", parts[-1]
        if token.startswith("pulumi:") or op in ("read", "read-replacement", "refresh", "discard", "discard-replaced"):
            continue
        old, new = step.get("oldState") or {}, step.get("newState") or {}
        action = {"same": "keep", "delete-replaced": "replace", "create-replacement": "replace", "replace": "replace", "import": "create", "import-replacement": "replace", "remove-pending-replace": "replace"}.get(op, op)
        if action not in ("keep", "create", "update", "replace", "delete"):
            report.skip(f"{name}: {label}", f"the operation {op} is not known")
            continue
        kept = bool(old.get("retainOnDelete"))
        change = seen.get(urn) if action == "replace" else None
        if change is None:
            change = Change(label, token, "forget" if kept and action == "delete" else action, type_=pulumi_type(token), kept=kept)
            seen[urn] = change
            changes.append(change)
        change.before = change.before or snaked(old.get("inputs") or old.get("outputs") or {})
        change.after = change.after or snaked(new.get("inputs") or {})
        change.forced = change.forced or [snake(k) for k in step.get("replaceReasons") or []]
        if old.get("protect") and change.action in ("delete", "replace"):
            change.note = "it is marked `protect`, so Pulumi refuses until that is removed"
    return changes


def pulumi_type(token):
    match = re.match(r"([\w-]+):([^:]*):(\w+)$", token)
    if not match:
        return token
    package, module, member = match.groups()
    module = module.split("/")[0]
    if package == "kubernetes":
        return "kubernetes_" + snake(member)
    prefix = {"gcp": "google", "azure": "azurerm", "azure-native": "azurerm"}.get(package, package)
    member = snake(re.sub(r"V\d$", "", member))
    name = "_".join(filter(None, [prefix, "" if module in ("index", "") else snake(module), member]))
    short = f"{prefix}_{member}"
    name = PULUMI.get(name, name)
    known = {**DATA, **IDENTITY, **SAFEGUARDS}
    return name if name in known or short not in known else short


# ---- rules

class Judge:
    def __init__(self, report, name, allowed):
        self.report, self.name, self.allowed = report, name, allowed

    def add(self, severity, rule, change, message):
        reason = self.allowed.get(change.address)
        if reason:
            self.report.allowed.append({"severity": severity, "rule": rule, "path": change.address, "line": 0, "message": message, "evidence": "", "reason": reason})
        else:
            self.report.add(severity, rule, change.address, 0, message)

    def judge(self, changes):
        fresh = {c.type for c in changes if c.action == "create"}
        for change in changes:
            self.report.checked += 1
            if change.action in ("delete", "replace"):
                self.destruction(change)
            if change.action in ("update", "replace"):
                self.weakened(change)
            if change.action in ("create", "update", "replace"):
                if change.blind:
                    if change.type in WATCHED:
                        self.report.skip(change.address, f"{change.kind} without its values; run describe-change-set with --include-property-values")
                    continue
                self.unknown(change)
                self.network(change)
                self.becomes_public(change, fresh)
                self.public_storage(change)
                self.access(change)
            if change.abandoned:
                self.add("LOW", "left-behind", change, ("A new one is created, and the old one" if change.action == "create" else "It") + " leaves the state but keeps running, so nobody manages or patches it from here. Make sure that this is intended.")
        self.count_shift(changes)
        self.renames(changes)

    def destruction(self, change):
        what = DATA.get(change.type)
        verb = "Replacing it destroys the old resource" if change.action == "replace" else "This deletes it"
        why = ""
        if change.forced:
            why = f" Forced by a change to {', '.join(f'`{p}`' for p in change.forced[:4])}."
        elif change.reason:
            why = " " + {"replace_because_tainted": "It is marked as tainted.", "replace_by_request": "It was asked for with -replace.", "replace_by_triggers": "A `replace_triggered_by` fired.",
                         "delete_because_no_resource_config": "Its block is no longer in the code.", "delete_because_no_module": "Its module is no longer in the code.",
                         "delete_because_count_index": "`count` got smaller.", "delete_because_each_key": "Its `for_each` key is gone.", "delete_because_enabled_false": "Its `enabled` is now false.", "delete_because_wrong_repetition": "The block switched between count, for_each, and neither.",
                         "delete_because_no_move_target": "A `moved` block points to a resource that does not exist."}.get(change.reason, "")
        extra = f" {change.note[0].upper()}{change.note[1:]}." if change.note else ""
        old = change.before
        if what and change.kept:
            return
        if what:
            if old.get("deletion_protection") is True or old.get("deletion_protection_enabled") is True:
                extra += " Deletion protection is still on, so the apply will stop with an error."
            elif old.get("skip_final_snapshot") is True:
                extra += " `skip_final_snapshot` is true, so no copy is kept."
            if change.type == "aws_s3_bucket" and not old.get("force_destroy"):
                extra += " Without `force_destroy` the delete fails while objects are in it."
            certain = "not sure" not in change.note
            self.add("HIGH" if certain else "MEDIUM", "data-loss", change, f"{verb}, and with it {what}.{why}{extra} Take a copy you have restored once, or keep it with `moved`, `prevent_destroy`, or a `removed` block.")
        elif change.type in IDENTITY and not change.kept:
            self.add("MEDIUM", "destroyed", change, f"{verb}: {IDENTITY[change.type]}.{why}{extra}")
        elif change.type in SAFEGUARDS and change.action == "delete":
            self.add("MEDIUM", "safeguard-removed", change, f"With it, {SAFEGUARDS[change.type]}.{why}")

    def weakened(self, change):
        before, after = flat(change.before), flat(change.after)
        for path, old in before.items():
            leaf = path.split(".")[-1]
            name = leaf if leaf != "enabled" else "_".join(p for p in path.split(".")[-3:] if not p.isdigit())
            new = after.get(path, None if path in after else UNKNOWN)
            if new is UNKNOWN or flagged(change.unknown, *steps(path)):
                continue
            shown = re.sub(r"\.\d+(?=\.|$)", "", path)
            if name in OFF and old is True and new is False:
                self.add(OFF[name][0], "protection-off", change, f"`{shown}` goes from true to false: {OFF[name][1]}.")
            elif name in ON and old is False and new is True:
                self.add(ON[name][0], "protection-off", change, f"`{shown}` goes from false to true: {ON[name][1]}.")
            elif leaf in ("backup_retention_period", "backup_retention_days", "snapshot_retention_limit", "retention_in_days", "soft_delete_retention_days") and number(old) and number(new) is not None and number(new) < number(old):
                gone = number(new) == 0 and leaf != "retention_in_days"
                self.add("HIGH" if gone else "MEDIUM", "protection-off", change, f"`{shown}` goes from {number(old)} to {number(new)}" + (": automated backups are switched off" + (", and AWS takes the database down to change it." if change.type == "aws_db_instance" else ".") if gone else " days, so older copies or logs are dropped.") if not (gone is False and number(new) == 0) else f"`{shown}` goes from {number(old)} to 0, which means that logs are kept forever.")
            elif leaf == "status" and old == "Enabled" and new in ("Suspended", "Disabled") and "versioning" in (change.type + path):
                self.add("MEDIUM", "protection-off", change, "Versioning is switched off: overwritten and deleted objects cannot be restored.")
            elif leaf in ("minimum_tls_version", "min_tls_version", "minimum_protocol_version") and tls(new) and tls(old) and tls(new) < tls(old):
                self.add("MEDIUM", "protection-off", change, f"`{shown}` is lowered, so older TLS versions are accepted.")

    def unknown(self, change):
        """Watched values that exist only after apply."""
        for key in WATCHED.get(change.type, ()):
            path = key.split(".")
            if change.written is not None and path[0] not in change.written:
                continue
            if flagged(change.unknown, *path) and not known_part(change.unknown, path[0]):
                self.report.skip(change.address, f"`{key}` is known only after apply; read it in the code or after the apply", incomplete=ACCEPT_UNKNOWN is False)
            elif change.unknown is None and holds_unknown(change.after.get(path[0])):
                self.report.skip(change.address, f"`{key}` is known only after apply; read it in the code or after the apply", incomplete=ACCEPT_UNKNOWN is False)

    def network(self, change):
        old, new = openings(change.type, change.before), openings(change.type, change.after)
        if change.action == "create":
            old = set()
        added = sorted(new - old, key=str)
        if not added:
            return
        ports = ports_text([(a, b) for a, b in added])
        worst = max(severity_of(a, b) for a, b in added)
        if worst == 0:
            return
        self.add("HIGH" if worst == 2 else "MEDIUM", "open-to-internet", change, f"It lets the whole internet in on {ports}" + (", which it did not before" if change.action != "create" else "") + ". Name the source ranges, or put it behind a load balancer, VPN, or session manager.")

    def becomes_public(self, change, fresh):
        """What was private gets a way in from the internet: a subnet, a machine, a load balancer, a cluster API."""
        before, after, kind = change.before, change.after, change.type
        if change.action in ("update", "replace"):
            old, new = flat(before), flat(after)
            for path, value in new.items():
                leaf = path.split(".")[-1]
                if leaf in GETS_PUBLIC and value is not old.get(path) and (old.get(path), value) == GETS_PUBLIC[leaf][0] and (leaf != "internal" or kind in ("aws_lb", "aws_alb", "aws_elb")):
                    self.add("MEDIUM", "open-to-internet", change, f"`{re.sub(r'[.][0-9]+(?=[.]|$)', '', path)}` goes from {str(old[path]).lower()} to {str(value).lower()}: {GETS_PUBLIC[leaf][1]}.")
            if kind == "google_compute_instance" and access_configs(after) and not access_configs(before) and before.get("network_interface"):
                self.add("MEDIUM", "open-to-internet", change, "It gets an `access_config`, which is a public address. Only the firewall stands before it now.")
        way = "its default route now goes to an internet gateway, so every subnet that uses this route table becomes public, with the machines that have a public address"
        if kind in ("aws_route_table", "aws_default_route_table") and change.action == "update" and to_gateway(items(after.get("route"))) and not to_gateway(items(before.get("route"))):
            self.add("MEDIUM", "open-to-internet", change, way[0].upper() + way[1:] + ". Is a private subnet among them?")
        elif kind == "aws_route" and to_gateway([{**after, "gateway_id": "igw-new"} if flagged(change.unknown, "gateway_id") and "aws_internet_gateway" in fresh else after]) and (
                change.action == "update" and not to_gateway([before]) or change.action == "create" and isinstance(after.get("route_table_id"), str)):  # a new table has no id yet
            self.add("MEDIUM", "open-to-internet", change, f"The route table exists already, and {way}. Is a private subnet among them?")

    def outputs(self, found):
        """Outputs that hold a secret and are not marked `sensitive`: the plan, the apply, and the CI log print them."""
        for change, reference in found:
            value = change.after.get("value")
            texts = [v for v in flat(value).values() if isinstance(v, str)] if value is not None else []
            name = change.address.removeprefix("output.")
            if any(CREDENTIAL_VALUE.search(t) for t in texts):
                self.add("HIGH", "secret-output", change, f"Its value holds a private key, a token, or an address with a password, and it is not marked `sensitive`{SHOWN}")
            elif value is not None and not texts:
                continue  # a number, a switch, or an empty list
            elif change.previous:
                self.add("HIGH", "secret-output", change, f"It was marked `sensitive` before this plan, and no longer is{SHOWN}")
            elif reference:
                self.add("HIGH", "secret-output", change, f"It returns `{reference}` and is not marked `sensitive`{SHOWN}")
            elif SECRET_NAME.search(name) and not NO_SECRET.search(name) and (value is None or any(len(t) >= 6 and not POINTER.match(t) for t in texts)):
                self.add("MEDIUM", "secret-output", change, f"By its name it holds a secret, and it is not marked `sensitive`{SHOWN}")

    def public_storage(self, change):
        after, before = change.after, change.before if change.action != "create" else {}
        if change.type in ("aws_s3_bucket", "aws_s3_bucket_acl"):
            acl = after.get("acl") or snake(after.get("access_control") or "").replace("_", "-")
            old = before.get("acl") or snake(before.get("access_control") or "").replace("_", "-")
            if acl in ("public-read", "public-read-write", "authenticated-read") and acl != old:
                self.add("HIGH", "public-storage", change, f"The ACL `{acl}` lets " + ("every AWS account" if acl == "authenticated-read" else "anyone") + (" read and write" if acl.endswith("write") else " read") + " the bucket. Serve public files through a CDN with a private bucket.")
        if change.type == "aws_s3_bucket_public_access_block" and change.action == "create":
            off = [k for k in ("block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets") if after.get(k) is False]
            if off:
                self.add("MEDIUM", "public-storage", change, f"It is created with {', '.join(f'`{k}`' for k in off)} off, although new buckets block public access by default.")
        if change.type == "azurerm_storage_container" and after.get("container_access_type") in ("blob", "container") and before.get("container_access_type") != after["container_access_type"]:
            self.add("HIGH", "public-storage", change, "Anyone can read the blobs in this container without signing in.")
        for key, wide, level in (("publicly_accessible", True, "MEDIUM"),):
            if change.action == "create" and after.get(key) is wide and change.type in DATA:
                self.add(level, "open-to-internet", change, "The database gets a public address, so only its firewall stands before it.")

    def access(self, change):
        after, before = change.after, change.before if change.action != "create" else {}
        # Google: member and binding resources, and public members on any of them
        if change.type.startswith("google_") and "_iam_" in change.type:
            role = after.get("role")
            members, old = {m for m in [after.get("member"), *items(after.get("members"))] if isinstance(m, str)}, {m for m in [before.get("member"), *items(before.get("members"))] if isinstance(m, str)}
            fresh = members - old if before.get("role") == role else members
            public = fresh & {"allUsers", "allAuthenticatedUsers"}
            if public:
                invoke = re.search(r"invoker", str(role))
                self.add("MEDIUM" if invoke else "HIGH", "public-access", change, f"It gives `{'allUsers' if 'allUsers' in public else 'allAuthenticatedUsers'}` the role `{role}`: " + ("anyone can call the service." if invoke else "anyone on the internet." if "allUsers" in public else "anyone with a Google account."))
            elif fresh and role in GCP_ROLES and re.match(r"google_(project|folder|organization)_iam", change.type):
                self.add(GCP_ROLES[role], "admin-access", change, f"It gives {len(fresh)} member(s) the role `{role}` on the whole {change.type.split('_')[1]}. Name the narrower role that is needed.")
        if change.type in ("aws_iam_role_policy_attachment", "aws_iam_user_policy_attachment", "aws_iam_group_policy_attachment", "aws_iam_policy_attachment", "aws_iam_role", "aws_iam_user", "aws_iam_group"):
            arns = {a for a in [after.get("policy_arn"), *items(after.get("managed_policy_arns"))] if isinstance(a, str)} - {a for a in [before.get("policy_arn"), *items(before.get("managed_policy_arns"))] if isinstance(a, str)}
            for arn in sorted(arns):
                if match := ADMIN_POLICIES.search(arn):
                    self.add("HIGH", "admin-access", change, f"It attaches `{match.group(1)}`, which is control over the account or its permissions.")
        if change.type == "azurerm_role_assignment" and after.get("role_definition_name") in AZURE_ROLES and after.get("role_definition_name") != before.get("role_definition_name"):
            role, wide = after["role_definition_name"], re.fullmatch(r"/subscriptions/[^/]+/?|/providers/Microsoft.Management/managementGroups/.*", str(after.get("scope") or ""))
            if AZURE_ROLES[role] == "HIGH" or wide:
                self.add(AZURE_ROLES[role], "admin-access", change, f"It assigns the role `{role}`" + (" on a whole subscription." if wide else "."))
        if change.type in ("kubernetes_cluster_role_binding", "kubernetes_role_binding"):
            name = [r.get("name") for r in items(after.get("role_ref")) if isinstance(r, dict)]
            if "cluster-admin" in name and "cluster-admin" not in [r.get("name") for r in items(before.get("role_ref")) if isinstance(r, dict)]:
                self.add("HIGH", "admin-access", change, "It binds `cluster-admin`, which is every right on every object.")
        old = {json.dumps(s, sort_keys=True) for s in statements(before)}
        for statement in statements(after):
            if json.dumps(statement, sort_keys=True) not in old:
                for severity, rule, text in judge_statement(statement, change.type):
                    self.add(severity, rule, change, text)

    # ---- shapes that point to a mistake in the code

    def count_shift(self, changes):
        """Removing an item from the middle of a `count` list moves every item after it."""
        gone, touched = Counter(), Counter()
        for change in changes:
            match = re.match(r"(.*)\[(\d+)\]$", change.address)
            if match:
                if change.action == "delete" and change.reason == "delete_because_count_index":
                    gone[match.group(1)] += 1
                elif change.action in ("update", "replace"):
                    touched[match.group(1)] += 1
        for base in gone:
            if touched[base]:
                change = next(c for c in changes if c.address.startswith(base + "["))
                self.add("MEDIUM", "count-shift", change, f"{gone[base]} instance(s) of `{base}` are deleted at the end and {touched[base]} others change. That is what removing an item from the middle of a `count` list looks like. Use `for_each` with stable keys and `moved` blocks.")

    def renames(self, changes):
        """A delete and a create of the same type with the same values: a rename without a `moved` block."""
        created = [c for c in changes if c.action == "create" and not c.previous]
        for change in changes:
            if change.action != "delete" or change.reason not in ("delete_because_no_resource_config", "delete_because_no_module", "delete_because_each_key", "delete_because_wrong_repetition", "delete_because_no_move_target"):
                continue
            for other in created:
                if other.type == change.type and alike(change.before, other.after):
                    self.add("MEDIUM", "rename-without-moved", change, f"`{other.address}` is created with the same values. If this is a rename, add `moved {{ from = {change.address}, to = {other.address} }}` and nothing is destroyed.")
                    created.remove(other)
                    break


def access_configs(data):
    return [c for n in items(data.get("network_interface")) if isinstance(n, dict) for c in items(n.get("access_config"))]


def to_gateway(routes):
    """Whether one of these routes sends every address to an internet gateway."""
    return any(isinstance(r, dict) and str(r.get("gateway_id") or "").startswith("igw-") and any(is_world(r[k]) for k in ("cidr_block", "ipv6_cidr_block", "destination_cidr_block", "destination_ipv6_cidr_block") if r.get(k)) for r in routes)


def new_outputs(data):
    """[(a Change for an output that this plan adds or changes and that is not marked sensitive, the secret attribute that it returns)]"""
    declared = ((data.get("configuration") or {}).get("root_module") or {}).get("outputs") or {}
    found = []
    for name, change in (data.get("output_changes") or {}).items():
        actions, code = change.get("actions") or [], declared.get(name) or {}
        if actions in (["no-op"], ["delete"], []) or any_true(change.get("after_sensitive")) or code.get("sensitive"):
            continue
        references = [str(r) for r in (code.get("expression") or {}).get("references") or []]
        if any(re.search(r"\.(?:arn|id|name|key_name|key_id|version|version_id|url|fingerprint\w*|public_key\w*|encrypted_\w+)$", r) for r in references) and change.get("after") is None:
            continue  # the address of a secret, not the secret
        found.append((Change(f"output.{name}", "output", "create", after={"value": change.get("after")}, previous="sensitive" if any_true(change.get("before_sensitive")) else ""), next((r for r in references if SECRET_ATTRIBUTE.search(r)), "")))
    return found


def alike(old, new):
    keys = [k for k, v in new.items() if v not in (None, [], {}, "", False) and k not in ("tags", "tags_all", "region", "timeouts") and k in old]
    return len(keys) >= 3 and sum(old[k] == new[k] for k in keys) >= 0.8 * len(keys)


def flat(value, prefix=""):
    """{dotted path: scalar} of nested maps and lists."""
    if isinstance(value, dict):
        pairs = value.items()
    elif isinstance(value, list):
        pairs = enumerate(value)
    else:
        return {prefix: value}
    found = {}
    for key, inner in pairs:
        found.update(flat(inner, f"{prefix}.{key}" if prefix else str(key)))
    return found


def steps(path):
    return [int(p) if p.isdigit() else p for p in path.split(".")]


def known_part(mask, key):
    """True when only parts of a list or map under `key` are unknown (they are judged by their known siblings)."""
    inner = mask.get(key) if isinstance(mask, dict) else None
    return key in ("ingress", "security_rule", "allow", "inbound_rule") and isinstance(inner, list) and not any(set(i) & {"cidr_blocks", "ipv6_cidr_blocks", "source_address_prefix", "from_port", "to_port"} for i in inner if isinstance(i, dict) and any_true({k: i[k] for k in set(i) & {"cidr_blocks", "ipv6_cidr_blocks", "source_address_prefix", "from_port", "to_port"}}))


def number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def tls(value):
    match = re.search(r"(?:TLS_?v?|^)(1)[._]?(\d)", str(value), re.I)
    return int(match.group(2)) + 1 if match else 0


def is_world(cidr):
    """0.0.0.0/0, ::/0, the names Azure uses, and the halves people write to get past a check for /0."""
    text = str(cidr).strip().lower()
    match = re.search(r"/(\d+)$", text)
    return text in ("*", "internet", "any", "0.0.0.0", "::") or bool(match and int(match.group(1)) <= 1)


def severity_of(low, high):
    if (low, high) == (None, None) or high - low > 1000 or any(low <= p <= high for p in RISKY_PORTS):
        return 2
    return 0 if low == high and low in WEB else 1


def ports_text(ranges):
    names = []
    for low, high in ranges[:6]:
        if (low, high) == (None, None):
            names.append("every port")
        elif low == high:
            names.append(f"port {low}" + (f" ({RISKY_PORTS[low]})" if low in RISKY_PORTS else ""))
        else:
            names.append(f"ports {low}-{high}")
    return ", ".join(dict.fromkeys(names)) + (" and more" if len(ranges) > 6 else "")


def span(low, high, protocol=None):
    protocol = str(protocol).lower()
    low, high = number(low), number(high)
    if protocol in ("icmp", "icmpv6", "58", "1"):
        return None
    if protocol in ("-1", "all") or low is None or low == -1 or (low, high) in ((0, 0), (0, 65535), (1, 65535)):
        return (None, None)
    high = low if high is None else high
    return (min(low, high), max(low, high))


def openings(kind, data):
    """{(low port, high port)} that this resource opens to every address."""
    found = set()

    def ingress(rule):
        sources = [*items(rule.get("cidr_blocks")), *items(rule.get("ipv6_cidr_blocks")), rule.get("cidr_ip"), rule.get("cidr_ipv6"), rule.get("cidr_ipv4")]
        if any(is_world(s) for s in sources if isinstance(s, str)):
            found.add(span(rule.get("from_port"), rule.get("to_port"), rule.get("protocol", rule.get("ip_protocol"))))

    def port_words(values):
        for value in items(values) or [None]:
            match = re.match(r"(\d+)(?:-(\d+))?$", str(value))
            yield (int(match.group(1)), int(match.group(2) or match.group(1))) if match else (None, None)

    if kind in ("aws_security_group", "aws_default_security_group"):
        for rule in [*items(data.get("ingress")), *items(data.get("security_group_ingress"))]:
            if isinstance(rule, dict):
                ingress(rule)
    elif kind == "aws_vpc_security_group_ingress_rule" or (kind == "aws_security_group_rule" and data.get("type") == "ingress"):
        ingress(data)
    elif kind == "google_compute_firewall" and str(data.get("direction") or "INGRESS") == "INGRESS" and not data.get("disabled"):
        if any(is_world(s) for s in items(data.get("source_ranges"))):
            for rule in items(data.get("allow")) + items(data.get("allows")):
                if isinstance(rule, dict) and str(rule.get("protocol")).lower() not in ("icmp", "1"):
                    found |= {(None, None) if r in ((0, 65535), (1, 65535)) else r for r in port_words(rule.get("ports"))}
    elif kind in ("azurerm_network_security_group", "azurerm_network_security_rule"):
        for rule in items(data.get("security_rule")) + items(data.get("security_rules")) if kind.endswith("group") else [data]:
            if isinstance(rule, dict) and str(rule.get("access")).lower() == "allow" and str(rule.get("direction")).lower() == "inbound" and str(rule.get("protocol")).lower() != "icmp":
                if any(is_world(s) for s in [rule.get("source_address_prefix"), *items(rule.get("source_address_prefixes"))] if s):
                    found |= set(port_words([p for p in [rule.get("destination_port_range"), *items(rule.get("destination_port_ranges"))] if p]))
    elif kind in ("digitalocean_firewall", "hcloud_firewall"):
        for rule in items(data.get("inbound_rule")) + items(data.get("rule")):
            if isinstance(rule, dict) and str(rule.get("direction") or "in") == "in" and str(rule.get("protocol")) != "icmp" and any(is_world(s) for s in items(rule.get("source_addresses")) + items(rule.get("source_ips"))):
                found |= set(port_words(rule.get("port_range") or rule.get("port")))
    elif kind == "google_sql_database_instance":
        networks = [n for s in items(data.get("settings")) if isinstance(s, dict) for i in items(s.get("ip_configuration")) if isinstance(i, dict) for n in items(i.get("authorized_networks"))]
        if any(isinstance(n, dict) and is_world(n.get("value")) for n in networks):
            found.add((5432, 5432) if "POSTGRES" in str(data.get("database_version")) else (3306, 3306))
    elif re.fullmatch(r"azurerm_(?:mssql|sql|postgresql|postgresql_flexible_server|mysql|mysql_flexible_server)_firewall_rule", kind):
        if data.get("start_ip_address") == "0.0.0.0" and data.get("end_ip_address") == "255.255.255.255":
            found.add((5432, 5432) if "postgres" in kind else (3306, 3306) if "mysql" in kind else (1433, 1433))
    elif kind == "openstack_networking_secgroup_rule_v2" and data.get("direction") == "ingress" and is_world(data.get("remote_ip_prefix")):
        found.add(span(data.get("port_range_min"), data.get("port_range_max"), data.get("protocol")))
    found.discard(None)
    return found


def statements(data):
    """Statements of every IAM document in the watched attributes, given as JSON text or as an object."""
    found = []

    def visit(value, depth=0):
        if depth > 6:
            return
        if isinstance(value, str) and '"Statement"' in value:
            try:
                visit(json.loads(value), depth + 1)
            except (ValueError, RecursionError):
                return
        elif isinstance(value, dict):
            if "Statement" in value:
                found.extend(s for s in items(value["Statement"]) if isinstance(s, dict))
            else:
                for inner in value.values():
                    visit(inner, depth + 1)
        elif isinstance(value, list):
            for inner in value:
                visit(inner, depth + 1)
    for key in POLICY_KEYS & set(data):
        visit(data[key])
    return found


def judge_statement(statement, kind):
    if statement.get("Effect") != "Allow":
        return
    actions, resources = [a for a in items(statement.get("Action")) if isinstance(a, str)], [r for r in items(statement.get("Resource")) if isinstance(r, str)]
    condition = statement.get("Condition") or {}
    principal = statement.get("Principal")
    everyone = principal == "*" or (isinstance(principal, dict) and "*" in items(principal.get("AWS")))
    trust = any(a.startswith("sts:AssumeRole") for a in actions)
    if everyone and not condition:
        what = "take over this role" if trust else "use it" if "bucket" not in kind else "do this with the bucket: " + ", ".join(actions[:3])
        yield "HIGH", "public-access", f"The policy names `*` as principal without a condition, so any AWS account or visitor can {what}. Name the accounts, or add a condition such as aws:PrincipalOrgID."
    federated = " ".join(str(p) for p in items(principal.get("Federated"))) if isinstance(principal, dict) else ""
    if "token.actions.githubusercontent.com" in federated:
        subjects = [str(v) for block in condition.values() if isinstance(block, dict) for k, values in block.items() if k.lower().endswith(":sub") or k.lower().endswith(":job_workflow_ref") for v in items(values)]
        if not subjects or any(re.fullmatch(r"\*|repo:\*.*", s) for s in subjects):
            yield "HIGH", "public-access", "The role trusts GitHub's OIDC provider without tying `token.actions.githubusercontent.com:sub` to your repository, so any repository on GitHub can assume it."
    if not principal and "*" in resources:
        if "*" in actions or "*:*" in actions:
            yield "HIGH", "admin-access", "The policy allows every action on every resource, which is full administrator access."
        else:
            wide = sorted(a for a in actions if re.fullmatch(r"(?:iam|sts|kms|secretsmanager|organizations|s3|ec2|lambda|rds|dynamodb|ssm):\*", a))
            if wide:
                yield ("HIGH" if {"iam:*", "organizations:*"} & set(wide) else "MEDIUM"), "admin-access", f"The policy allows {', '.join(f'`{a}`' for a in wide[:4])} on every resource. Name the actions and the resources."
            if "iam:PassRole" in actions and not condition:
                yield "MEDIUM", "admin-access", "`iam:PassRole` on every resource lets the holder hand a stronger role to a service it controls. Name the role."
    if statement.get("NotAction") and "*" in resources and not principal:
        yield "MEDIUM", "admin-access", "`Allow` with `NotAction` grants everything that is not listed, including services that AWS adds later."


WATCHED = {
    **{t: ("ingress",) for t in ("aws_security_group", "aws_default_security_group")},
    "aws_security_group_rule": ("cidr_blocks", "ipv6_cidr_blocks"), "aws_vpc_security_group_ingress_rule": ("cidr_ipv4", "cidr_ipv6"), "google_compute_firewall": ("source_ranges",),
    "azurerm_network_security_group": ("security_rule",), "azurerm_network_security_rule": ("source_address_prefix",),
    "aws_iam_policy": ("policy",), "aws_iam_role": ("assume_role_policy", "inline_policy"), "aws_iam_role_policy": ("policy",), "aws_iam_user_policy": ("policy",), "aws_iam_group_policy": ("policy",),
    "aws_iam_role_policy_attachment": ("policy_arn",), "aws_iam_user_policy_attachment": ("policy_arn",), "aws_s3_bucket_policy": ("policy",), "aws_kms_key": ("policy",), "aws_sqs_queue_policy": ("policy",),
    "aws_db_instance": ("publicly_accessible",), "aws_s3_bucket_acl": ("acl",), "aws_ecr_repository_policy": ("policy",), "aws_secretsmanager_secret_policy": ("policy",), "aws_sns_topic_policy": ("policy",),
    "google_project_iam_member": ("role", "member"), "google_storage_bucket_iam_member": ("member",), "azurerm_role_assignment": ("role_definition_name",),
}
ACCEPT_UNKNOWN = False


def table(changes, limit=40):
    """Counts per type, the destructive ones first."""
    rows = {}
    for change in changes:
        if change.action != "keep":
            rows.setdefault(change.kind, Counter())[change.action] += 1
    if not rows:
        return ["No changes."]
    columns = ["create", "update", "replace", "delete"]
    width = min(60, max(len(k) for k in rows))
    order = sorted(rows, key=lambda k: (-rows[k]["delete"] - rows[k]["replace"], -rows[k]["update"], k))
    out = [f"{'type':<{width}} " + " ".join(f"{c:>7}" for c in columns)]
    out += [f"{k[:width]:<{width}} " + " ".join(f"{rows[k][c] or '-':>7}" for c in columns) for k in order[:limit]]
    if len(order) > limit:
        out.append(f"... and {len(order) - limit} more types")
    total = Counter()
    for counter in rows.values():
        total.update(counter)
    return [*out, f"{'total':<{width}} " + " ".join(f"{total[c] or '-':>7}" for c in columns)]


def read(data, report, name):
    if isinstance(data, dict):
        if isinstance(data.get("resource_changes"), list) or ("format_version" in data and {"planned_values", "output_changes", "configuration"} & set(data)):
            data.setdefault("resource_changes", [])
            return read_terraform(data, report, name)
        if isinstance(data.get("Changes"), list) and ("ChangeSetName" in data or "StackId" in data or "ChangeSetId" in data or any("ResourceChange" in c for c in data["Changes"] if isinstance(c, dict))):
            return read_change_set(data, report, name)
        if isinstance(data.get("steps"), list) or "changeSummary" in data:
            data.setdefault("steps", [])
            return read_pulumi(data, report, name)
        if "encrypted_data" in data and "encryption_version" in data:
            report.skip(name, "an encrypted OpenTofu file; `tofu show -json` with the same encryption settings writes the plan in readable form")
            return None
        if "terraform_version" in data and ("resources" in data or "values" in data):
            report.skip(name, "this is a state, not a plan; run `terraform plan -out tfplan` and `terraform show -json tfplan`")
            return None
    report.skip(name, "not a plan this script knows (terraform show -json, describe-change-set, pulumi preview --json)")
    return None


def load(raw, report, name):
    if raw[:2] == b"PK":
        report.skip(name, "a binary plan file; convert it with `terraform show -json` or `tofu show -json`")
        return None
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"  # PowerShell 5 writes UTF-16 with >
    text = raw.decode(encoding, "replace")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        first = text.lstrip().split("\n", 1)[0]
        if '"@level"' in first or '"type":"version"' in first:
            report.skip(name, "the event stream of `terraform plan -json`, which has no values; run `terraform plan -out tfplan` and `terraform show -json tfplan`")
        else:
            report.skip(name, "not valid JSON")
        return None


def main():
    global ACCEPT_UNKNOWN
    parser = argparse.ArgumentParser(description="Lists what a Terraform, OpenTofu, CloudFormation, or Pulumi plan would destroy, expose to the internet, or stop protecting. Never prints property values.")
    parser.add_argument("plan", nargs="*", default=["-"], help="plan JSON files, or - for standard input (default)")
    parser.add_argument("--allow", action="append", default=[], metavar="ADDRESS=REASON", help="accept the findings on this address, with the reason a reviewer will read")
    parser.add_argument("--accept-unknown", action="store_true", help="values known only after apply are listed, but do not turn the exit code into 2")
    apei_report.add_arguments(parser)
    args = parser.parse_args()
    ACCEPT_UNKNOWN = args.accept_unknown
    report = apei_report.Report("plan-risk", "resource")
    allowed = {}
    for item in args.allow:
        address, _, reason = item.rpartition("=")
        if not address or len(reason.strip()) < 4:
            parser.error(f"--allow needs ADDRESS=REASON: {item}")
        allowed[address.strip()] = reason.strip()
    tables, used, empty, looked = [], set(), 0, 0
    for name in args.plan:
        try:
            raw = sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()
        except OSError as error:
            report.skip(name, error.strerror or "unreadable")
            continue
        label = "standard input" if name == "-" else name
        data = load(raw, report, label)
        try:
            changes = read(data, report, label) if data is not None else None
            if changes is None:
                continue
            judge = Judge(report, label, allowed)
            judge.judge(changes)
            outputs = new_outputs(data) if "output_changes" in data else []
            judge.outputs(outputs)
        except (AttributeError, TypeError, ValueError, KeyError, IndexError) as error:
            report.skip(label, f"it does not have the structure of a plan, so it was not read to the end ({type(error).__name__})")
            continue
        used |= {c.address for c in changes} | {c.address for c, _ in outputs}
        tables += ["", *([f"{label}:"] if len(args.plan) > 1 else []), *table(changes)]
        empty, looked = empty + (not (changes or outputs)), looked + len(outputs)
    for address in sorted(set(allowed) - used):
        report.note(f"--allow {address}: no such resource in the plan")
    if not report.checked and (looked or empty):  # a plan of outputs alone, or one that was read to the end and holds nothing
        report.checked, report.unit = (looked, "output") if looked else (empty, "empty plan")
    report.notes += tables + ([""] if tables else [])
    return report.finish(args)


if __name__ == "__main__":
    apei_report.run(main)
