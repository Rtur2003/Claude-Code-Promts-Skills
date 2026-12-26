# Vendor commands that delete, overwrite, or publish. One line per tool: its names, what the
# arguments look like, and which reason applies. Used by irreversible.awk.
#
# The pattern is matched against the arguments joined with spaces, with a space at both ends.
# --help and --dry-run are handled before this table is read.

function vendor(names, pattern, why,    n, i, name) {
  vendors++
  vendor_args[vendors] = pattern; vendor_why[vendors] = why
  n = split(names, name, " ")
  for (i = 1; i <= n; i++) vendor_by[name[i]] = vendor_by[name[i]] " " vendors
}

function load_vendors() {
  vendor_reason["cloud"] = "This deletes a hosted resource, and its data goes with it. List it first, confirm the account or project, and check that a backup exists."
  vendor_reason["store"] = "This deletes stored objects or backups in bulk. List what matches first, and confirm the bucket or repository."
  vendor_reason["data"] = "This drops tables, columns, or whole databases. Confirm which database the connection points to and that a backup exists."
  vendor_reason["shadow"] = "Prisma resets the shadow database, so a real database in that position loses its data. Confirm the URL is an empty scratch database."
  vendor_reason["publish"] = "Publishing to or removing from a public registry cannot be fully undone. Confirm the version and registry, or do a dry run first."
  vendor_reason["volume"] = "This removes a storage volume or a virtual machine disk together with what is on it. List it first, and confirm that nothing uses it."
  vendor_reason["user"] = "This removes a user account together with its home directory. Copy what is needed first, or remove the account without its files."
  vendor_reason["device"] = "This erases the device, including its stored settings and keys. Read the flash or settings out first if you need them."
  vendor_reason["fuse"] = "Fuse bits can be written once and never cleared, and a wrong one makes the chip unusable. Read the summary first and confirm chip, port, and value."
  vendor_reason["cron"] = "crontab -r deletes every scheduled job of this user without asking. Save them first with crontab -l > crontab.bak."
  vendor_reason["env"] = "This replaces the local env file, and values that exist only there are lost. Copy the file first, or pull into a new name."

  # Hosting and cloud
  vendor("eksctl", " delete (cluster|nodegroup|fargateprofile|iamserviceaccount|addon) ", "cloud")
  vendor("firebase", " ((firestore|database|functions|apps|dataconnect)[a-z:]*:(delete|remove)|hosting:(disable|sites:delete)) ", "cloud")
  vendor("vercel vc now", " (rm|remove) ", "cloud")
  vendor("vercel vc now", " env pull .*(--yes|-y) ", "env")
  vendor("wrangler", " delete ", "cloud")
  vendor("bq", " rm ", "cloud")
  vendor("netlify ntl", " (sites:delete|blobs:delete) ", "cloud")
  vendor("railway", " (down|delete) ", "cloud")
  vendor("supabase", " (projects|branches|functions) delete ", "cloud")
  vendor("neon neonctl", " (projects?|branch(es)?|databases?|roles?) delete ", "cloud")
  vendor("pscale", " (database|branch|password) delete ", "cloud")
  vendor("atlas", " (clusters|projects|deployments|backups) .*delete | schema clean ", "cloud")
  vendor("turso", " (db|group) destroy ", "cloud")
  vendor("doctl hcloud linode-cli scw exo civo oci openstack ibmcloud vultr-cli upctl", " (delete|destroy|terminate) ", "cloud")
  vendor("kops", " delete cluster ", "cloud")
  vendor("eb", " terminate ", "cloud")
  vendor("serverless sls", " remove ", "cloud")
  vendor("amplify", " delete ", "cloud")
  vendor("argocd", " app delete ", "cloud")
  vendor("flux istioctl", " uninstall ", "cloud")
  vendor("nomad", " stop .*-purge ", "cloud")
  vendor("vault", " (delete|kv (destroy|metadata delete)|(secrets|auth) disable) ", "cloud")
  vendor("glab", " (repo|project|release|variable) (delete|remove) ", "cloud")
  vendor("hf huggingface-cli", " (repos?|buckets?|repo-files) delete ", "cloud")
  vendor("consul", " kv delete .*-recurse", "data")
  vendor("databricks", " (fs rm .*(-r|--recursive) |[a-z-]+ (permanent-)?delete(-[a-z]+)? )", "cloud")
  vendor("velero", " (backup|schedule) delete ", "store")
  vendor("rclone", " (purge|delete) ", "store")
  vendor("restic", " forget .*--prune ", "store")
  vendor("borg", " (delete|prune) ", "store")
  vendor("mc", " rb | rm .*(-r|--recursive) ", "store")
  vendor("b2", " (bucket delete|delete-bucket|rm) ", "store")
  vendor("s3cmd s5cmd", " rb | (del|rm) ", "store")

  # Databases and queues
  vendor("alembic flask", " downgrade ", "data")
  vendor("prisma", " db push .*--accept-data-loss ", "data")
  vendor("prisma", " migrate diff .*--shadow-database-url", "shadow")
  vendor("drizzle-kit", " push .*--force ", "data")
  vendor("knex", " migrate:rollback .*--all ", "data")
  vendor("sequelize sequelize-cli", " (db:drop|db:migrate:undo:all) ", "data")
  vendor("typeorm typeorm-ts-node-commonjs typeorm-ts-node-esm", " schema:drop ", "data")
  vendor("mikro-orm", " (schema|migration|database):(drop|fresh) ", "data")
  vendor("airflow", " (db (reset|clean)|dags delete) ", "data")
  vendor("mix", " ecto\\.(drop|reset) ", "data")
  vendor("dotnet dotnet-ef", " database drop ", "data")
  vendor("php console", " doctrine:(database|schema):drop ", "data")
  vendor("flyway", " clean ", "data")
  vendor("liquibase", " (drop-all|dropAll) ", "data")
  vendor("dbmate migrate", " drop ", "data")
  vendor("goose", " (reset|down-to) ", "data")
  vendor("pg_restore", " (--clean|-c) ", "data")
  vendor("mongorestore", " --drop ", "data")
  vendor("convex", " import .*--replace(-all)? ", "data")
  vendor("rabbitmqctl", " (reset|force_reset|delete_vhost|delete_queue|purge_queue) ", "data")
  vendor("kafka-topics kafka-topics.sh", " --delete ", "data")
  vendor("influx", " ((bucket|org|v1 dbrp) )?delete ", "data")
  vendor("nats", " (stream|str|kv|object|obj|consumer|con) (rm|del|purge|delete) ", "data")
  vendor("pg_dropcluster", " ", "data")
  vendor("etcdctl", " del .*(--prefix|--from-key) ", "data")

  # Publishing. semantic-release and release-it only publish from a laptop when told to.
  vendor("semantic-release", " --no-ci ", "publish")
  vendor("release-it", " --ci ", "publish")
  vendor("goreleaser", " release ", "publish")
  vendor("mvn mvnw", " (deploy|release:perform|deploy:deploy(-file)?) ", "publish")
  vendor("dart flutter", " pub publish ", "publish")
  vendor("pod", " trunk (push|delete) ", "publish")
  vendor("mix", " hex\\.publish ", "publish")
  vendor("helm nuget", " push ", "publish")
  vendor("luarocks anaconda", " upload ", "publish")
  vendor("crane oras", " (push|delete) ", "publish")
  vendor("eas", " submit ", "publish")

  # Hardware. esptool 5 spells its commands with a hyphen and still accepts the old names.
  vendor("esptool esptool.py idf.py", " erase[_-](flash|region) ", "device")
  vendor("nrfjprog", " (--eraseall|-e|--recover) ", "device")
  vendor("st-flash", " erase ", "device")
  vendor("fastboot", " (erase|-w|flashing unlock|oem unlock) ", "device")
  vendor("espefuse espefuse.py idf.py", " (burn[_-]|efuse-burn|write[_-]protect[_-]efuse|read[_-]protect[_-]efuse|set[_-]flash[_-]voltage)", "fuse")
  vendor("avrdude", " -U ?(l|h|e)?(fuse|lock)[0-9]?:w:", "fuse")

  # Volumes and accounts on this machine
  vendor("lvremove vgremove pvremove", " [^-]", "volume")
  vendor("btrfs", " (subvolume|sub) delete ", "volume")
  vendor("virsh", " (undefine .*--(remove-all-storage|storage)|vol-delete|vol-wipe) ", "volume")
  vendor("colima docker-machine", " (delete|rm) ", "volume")
  vendor("userdel", " (-[a-z]*r[a-z]*|--remove) ", "user")
  vendor("deluser", " --remove-(home|all-files) ", "user")

  vendor("crontab", " -[a-z]*r[a-z]* ", "cron")
}

function check_table(prog, w, i, n,    text, id, k, count_id, word) {
  if (!vendors) load_vendors()
  if (!(prog in vendor_by)) return 0
  text = " "
  for (k = i; k <= n; k++) { word = w[k]; gsub(/[ \t\n]/, "_", word); text = text word " " }      # a message stays one word
  if (prog == "alembic" && index(text, " --sql ")) return 0        # prints SQL, changes nothing
  if (prog == "flask" && index(text, " db ") == 0) return 0
  if (prog == "goreleaser" && text ~ / (--snapshot|--skip=[a-z,]*publish)/) return 0
  if (prog == "crontab" && index(text, " -i")) return 0            # asks by itself
  count_id = split(vendor_by[prog], id, " ")
  for (k = 1; k <= count_id; k++)
    if (text ~ vendor_args[id[k]]) { flag("ask", vendor_reason[vendor_why[id[k]]]); return 1 }
  return 0
}

# Transactions on a real chain. A local node or a public test network is ordinary work.
function check_chain(prog, w, i, n,    text) {
  if (prog !~ /^(forge|cast|hardhat|anchor|solana|near|sui|aptos)$/) return 0
  text = tolower(join_from(w, i, n, " ")) " "
  if (text ~ /localhost|127\.0\.0\.1|0\.0\.0\.0|:8545|localnet|anvil|hardhat |devnet|testnet|sepolia|holesky|hoodi|goerli|amoy|fuji|mumbai/) return 1
  if ((prog == "forge" && text ~ /^(script|create) .*--(broadcast|resume) /) \
      || (prog == "cast" && text ~ /^(send|publish) /) \
      || (prog == "hardhat" && text ~ /^(run|deploy|ignition deploy) .*--network [a-z$]/) \
      || (prog == "anchor" && text ~ /^(deploy|upgrade) .*mainnet/) \
      || (prog == "solana" && text ~ /^(program (deploy|close|upgrade)|transfer) /) \
      || (prog ~ /^(near|sui|aptos)$/ && text ~ /mainnet/ && text ~ /(deploy|publish|transfer|delete)/))
    flag("ask", "This sends a transaction that nobody can take back, and it spends real funds on a main network. Simulate it without broadcasting first, and confirm chain, account, and amount.")
  return 1
}
