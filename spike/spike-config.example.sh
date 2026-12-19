# Copy to spike-config.sh, fill in, then:  source spike-config.sh      (no secrets in this file)
export DATABRICKS_CONFIG_PROFILE=<cli profile for the CLIENT DEV workspace>
export SPIKE_WAREHOUSE_ID=<pro or serverless SQL warehouse id>
# Three tables; one must end in .orders and one in .customer (TPC-H columns). samples.* if available, else synthetic:
export SPIKE_TABLES=samples.nyctaxi.trips,samples.tpch.orders,samples.tpch.customer
export SPIKE_TEST_GROUP=<test group for CAN_RUN grants>
export SPIKE_PLATFORM_GROUP=<test group for CAN_MANAGE grants>
export SPIKE_LAKEBASE_ENDPOINT=projects/<project>/branches/<branch>/endpoints/<endpoint>
# Optional (multi-user tests):
# export SPIKE_SECOND_USER=<second test user email>
# export SPIKE_NO_ACCESS_TABLE=<catalog.schema.table the test user can see but not SELECT>
# Only if samples.* is unavailable:
# export SPIKE_SYNTH_SCHEMA=<catalog>.<sandbox schema>
