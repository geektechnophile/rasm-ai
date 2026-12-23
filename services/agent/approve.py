"""Executing an approved proposal (section 8.1).

Approval is the owner's hand: only then does the change happen. Everything is recorded as
a tool call of a short run, so the run log's undo really reverses it (section 8.5).
"""
import json


def execute(store, proposal):
    action, patch = proposal["action"], proposal.get("patch") or {}
    if isinstance(patch, str):
        patch = json.loads(patch)
    target = proposal.get("target_id")
    run = store.run_start(_job(store), f"approved proposal {proposal['id']}: {action}")
    try:
        if action == "archive":
            result = store.apply("seed_status", id=target, status="archived")
        elif action == "revive":
            result = store.apply("seed_status", id=target, status="seed")
        elif action == "merge":
            result = store.apply("seed_status", id=target, status="archived")   # the other keeps living
            store.edge(created_by="owner", src_type="thought_seeds", src_id=patch.get("into") or target,
                       dst_type="thought_seeds", dst_id=target, relation="relates_to",
                       reason="approved merge")
        elif action == "add_principle":
            result = store.apply("principle_save", statement=patch["statement"],
                                 kind=patch.get("kind", "principle"), domain=patch.get("domain", "mixed"),
                                 rationale=patch.get("rationale"))
        elif action == "edit_principle":
            result = store.apply("principle_save", id=target, statement=patch["statement"],
                                 rationale=patch.get("rationale"))               # a new version
        elif action == "add_goal":
            result = store.apply("goal_add", title=patch["title"],
                                 domain=patch.get("domain", "professional"),
                                 area=patch.get("area"), cadence_days=patch.get("cadence_days", 7),
                                 target_date=patch.get("target_date"))
        elif action == "edit_goal":
            result = store.apply("goal_edit", id=target, changes=patch)
        elif action == "delete":
            result = store.apply("forget_idea", id=target)                       # the owner asked for the erase
        else:
            result = {"error": "E_VALIDATION", "message": f"no such proposal action: {action}"}
    except Exception as e:
        store.run_update(run["id"], stop_reason=f"ERROR: {str(e)[:120]}", ended_at=None)
        return {"error": "E_INTERNAL", "message": str(e)[:200]}
    undo = (result or {}).get("undo") if isinstance(result, dict) else None
    store.tool_record(run_id=run["id"], step=0, tool=f"approve:{action}",
                      args={"proposal_id": proposal["id"], "patch": patch},
                      result=str(result)[:6000], state="done",
                      undo={"undo_apply": undo} if undo else None)
    store.run_update(run["id"], steps=1, stop_reason="GOAL_MET")
    return {"ok": True, "result": result, "run_id": run["id"]}


def _job(store):
    job = store.job_put(kind="proposal", idem_key=f"proposal:{_one()}", payload={},
                        budget="micro", priority=3, origin="owner", depth=1)
    return job["id"]



def _one():
    import uuid
    return uuid.uuid4().hex
