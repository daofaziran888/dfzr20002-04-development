"""HTTP 端到端冒烟：不依赖 httpx，直接用 ASGI 协议调用真实路由。

单独运行：.venv/bin/python tests/smoke_http.py
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.main import app
from app.store import store


async def asgi_call(method: str, path: str, body: dict | None = None,
                    query: str = "") -> tuple[int, dict]:
    raw = json.dumps(body).encode() if body is not None else b""
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "headers": [
            (b"host", b"testserver"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode()),
        ],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }
    chunks: list[bytes] = []

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            send.status = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    send.status = 200
    await app(scope, receive, send)
    payload = json.loads(b"".join(chunks).decode() or "{}")
    return send.status, payload


def call(method, path, body=None, query=""):
    return asyncio.run(asgi_call(method, path, body, query))


def main() -> None:
    # 登记测试方案 + 物料
    status, payload = call("POST", "/api/design", {"values": {
        "设计风格": "冒烟科技风", "结构材料": "铝合金", "搭建高度": "6",
        "用电负荷": "80", "登记编号": "DESI-SMOKE", "负责人": "审核员甲",
        "生效版本": "v1.0", "备注说明": "BOOT-A01",
    }})
    assert payload["ok"], payload
    design_id = payload["entry"]["id"]

    status, payload = call("POST", "/api/material", {"values": {
        "物料名称": "冒烟板材", "规格型号": "18mm", "配额数量": 10,
        "所属施工": "木工", "登记编号": "MATE-SMOKE", "负责人": "刘施工",
        "生效版本": "v1.0", "备注说明": "BOOT-A01",
    }})
    assert payload["ok"], payload
    material_id = payload["entry"]["id"]

    # 1. 无签结领料被拒
    status, payload = call("POST", f"/api/material/{material_id}/actions",
                           {"action": "领用物料"})
    assert not payload["ok"]
    print("1) 无签结领料被拒:", payload["message"])

    # 2. 提交确认
    status, payload = call("POST", f"/api/design/{design_id}/actions",
                           {"action": "提交确认"})
    assert payload["ok"], payload

    # 3. 委托给乙
    status, payload = call("POST", "/api/exhibition/delegations", {
        "booth_no": "BOOT-A01", "design_id": design_id,
        "delegate": "审核员乙", "operator": "负责人张策展", "reason": "冒烟",
    })
    assert status == 200, payload
    delegation_id = payload["delegation"]["id"]
    print("2) 委托生效，失效待办数:", len(payload["invalidated_todos"]))

    # 4. 甲待办失效、乙有待办
    _, payload = call("GET", "/api/exhibition/review-todos",
                      query="reviewer=%E5%AE%A1%E6%A0%B8%E5%91%98%E7%94%B2")
    jia = [t for t in payload["items"] if t["design_id"] == design_id]
    assert all(t["状态"] == "已失效" for t in jia)
    _, payload = call("GET", "/api/exhibition/review-todos",
                      query="reviewer=%E5%AE%A1%E6%A0%B8%E5%91%98%E4%B9%99")
    yi = [t for t in payload["items"]
          if t["design_id"] == design_id and t["状态"] == "待处理"]
    assert len(yi) == 1
    print("3) 甲待办失效，乙待办待处理 ✓")

    # 5. 甲提交被拒（业务拒绝 ok=false）
    status, payload = call("POST", f"/api/design/{design_id}/actions",
                           {"action": "审核方案", "operator": "审核员甲"})
    assert not payload["ok"]
    print("4) 甲提交被拒:", payload["message"])

    # 6. 乙提交通过
    status, payload = call("POST", f"/api/design/{design_id}/actions",
                           {"action": "审核方案", "operator": "审核员乙"})
    assert payload["ok"], payload
    _, payload = call("GET", "/api/exhibition/review-signoffs",
                      query="booth_no=BOOT-A01")
    signoff = [s for s in payload["items"] if s["design_id"] == design_id][0]
    print("5) 乙审核通过，签结:", signoff["签结编号"])

    # 7. 木工班凭签结领料
    status, payload = call("POST", f"/api/material/{material_id}/actions", {
        "action": "领用物料", "operator": "木工班",
        "options": {"signoff_id": signoff["id"]},
    })
    assert payload["ok"], payload
    print("6) 木工班领料:", payload["message"])

    # 8. 跨展位签结被拒（A02 物料3）
    status, payload = call("POST", "/api/material/3/actions", {
        "action": "领用物料", "operator": "木工班",
        "options": {"signoff_id": signoff["id"]},
    })
    assert not payload["ok"]
    print("7) 跨展位签结被拒:", payload["message"])

    # 9. 结束委托，甲不能再领审批
    status, payload = call(
        "POST", f"/api/exhibition/delegations/{delegation_id}/end",
        {"operator": "负责人张策展"})
    assert payload["ok"], payload
    design = store.find("design", design_id)
    design["status"] = "待确认"
    design["pending"] = True
    status, payload = call("POST", f"/api/design/{design_id}/actions",
                           {"action": "审核方案", "operator": "审核员甲"})
    assert not payload["ok"]
    print("8) 委托结束后甲提交被拒:", payload["message"])

    # 10. 非法委托（展位方案不匹配）HTTP 400
    status, payload = call("POST", "/api/exhibition/delegations", {
        "booth_no": "BOOT-A02", "design_id": design_id,
        "delegate": "审核员乙", "operator": "负责人张策展",
    })
    assert status == 400
    print("9) 范围不匹配委托 400:", payload["detail"])

    # 清理
    for table in ("design", "material", "review_delegation", "review_todo",
                  "review_signoff"):
        rows = store.rows(table)
        doomed = [
            row for row in rows
            if int(row.get("id", 0)) in (design_id, material_id)
            or row.get("design_id") == design_id
        ]
        for row in doomed:
            rows.remove(row)
    store.rebuild_indices()
    print("\n全部 HTTP 冒烟断言通过 ✔")


if __name__ == "__main__":
    main()
