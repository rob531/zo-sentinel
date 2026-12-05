{
        "total_rows": int,
        "servers_affected": int,
        "by_state": [{"state": str, "count": int}, ...],
        "by_source": [{"source": str, "count": int}, ...],
        "by_risk_tier": [{"risk_tier": str, "count": int}, ...],
        "top_servers": [
            {
                "server_id": int,
                "name": str,
                "risk_tier": str,
                "source": str,
                "updated_at": datetime
            },
            ...
        ]
    }