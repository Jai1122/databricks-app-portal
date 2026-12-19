"""Test definitions for the Genie Agents API, built only from Databricks sample tables."""
from common.canonical import canonicalize
from common.ids import new_id


def minimal_definition(tables: list[str]) -> dict:
    return canonicalize({
        "config": {"sample_questions": [{"id": new_id(), "question": "How many rows are there?"}]},
        "resources": {"tables": [{"identifier": tables[0]}]},
        "instructions": {"text_instruction": {"id": new_id(), "content": "Spike test agent. Answer concisely."}},
    })


def rich_definition(tables: list[str]) -> dict:
    """Uses every section valid for the TPC-H sample tables (orders + customer)."""
    orders = next(t for t in tables if t.endswith(".orders"))
    customer = next(t for t in tables if t.endswith(".customer"))
    return canonicalize({
        "config": {"sample_questions": [
            {"id": new_id(), "question": "How many orders were placed per year?"},
            {"id": new_id(), "question": "Which market segment has the most customers?"},
            {"id": new_id(), "question": "What is the average order value by order priority?"},
        ]},
        "resources": {"tables": [
            {"identifier": orders, "description": "One row per order.",
             "column_configs": [{"column": "o_totalprice", "description": "Order value in USD",
                                 "synonyms": ["order value", "revenue"]}]},
            {"identifier": customer, "description": "One row per customer.",
             "column_configs": [{"column": "c_mktsegment", "description": "Market segment",
                                 "synonyms": ["segment"]}]},
        ]},
        "instructions": {
            "text_instruction": {"id": new_id(), "content": "Spike rich agent.\nUse calendar years.\nRound money to 2 decimals."},
            "example_question_sqls": [
                {"id": new_id(), "question": "Total order value per year",
                 "sql": f"SELECT year(o_orderdate) AS yr, round(sum(o_totalprice), 2) AS total\nFROM {orders}\nGROUP BY 1\nORDER BY 1"},
                {"id": new_id(), "question": "Orders for a priority",
                 "sql": f"SELECT count(*) AS n FROM {orders} WHERE o_orderpriority = :priority",
                 "usage_guidance": "Use when the user names an order priority.",
                 "parameters": [{"name": "priority", "type_hint": "STRING", "description": "Order priority",
                                 "default_value": {"values": ["1-URGENT"]}}]},
            ],
            "join_specs": [{
                "id": new_id(),
                "left": {"identifier": orders, "alias": "orders"},
                "right": {"identifier": customer, "alias": "customer"},
                "sql": "`orders`.`o_custkey` = `customer`.`c_custkey`",
                "relationship_type": "GENIE_AGENT_JOIN_RELATIONSHIP_TYPE_MANY_TO_ONE",
            }],
            "sql_snippets": {
                "filters": [{"id": new_id(), "sql": "orders.o_orderstatus = 'F'", "display_name": "fulfilled orders",
                             "synonyms": ["completed orders"]}],
                "expressions": [{"id": new_id(), "sql": "year(orders.o_orderdate)", "alias": "order_year",
                                 "display_name": "order year"}],
                "measures": [{"id": new_id(), "sql": "sum(orders.o_totalprice)", "alias": "total_order_value",
                              "display_name": "total order value"}],
            },
        },
        "benchmarks": {"questions": [
            {"id": new_id(), "question": "How many customers are there?",
             "answer": [{"format": "GENIE_AGENT_BENCHMARK_ANSWER_FORMAT_SQL", "content": f"SELECT count(*) FROM {customer}"}]},
            {"id": new_id(), "question": "How many orders are there?",
             "answer": [{"format": "GENIE_AGENT_BENCHMARK_ANSWER_FORMAT_SQL", "content": f"SELECT count(*) FROM {orders}"}]},
            {"id": new_id(), "question": "Total order value in 1995",
             "answer": [{"format": "GENIE_AGENT_BENCHMARK_ANSWER_FORMAT_SQL",
                         "content": f"SELECT round(sum(o_totalprice), 2) FROM {orders} WHERE year(o_orderdate) = 1995"}],
             "evaluation_note": "Result should be a single number."},
        ]},
    })
