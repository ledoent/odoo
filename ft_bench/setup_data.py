"""Demo data for the benchmark. Run in `odoo shell`. Prints one TARGETS{...} line."""
import json

from lxml import etree

from odoo import Command

company = [("company_id", "in", (False, env.company.id))]
partners = env["res.partner"].search(company, limit=40)
products = env["product.product"].search([("sale_ok", "=", True), *company], limit=30)
Move = env["account.move"]
if Move.search_count([("ref", "=like", "bench-%")]) < 500:
    moves = Move.create([{
        "move_type": "out_invoice", "ref": f"bench-{i}",
        "partner_id": partners[i % len(partners)].id,
        "invoice_date": "2026-11-%02d" % (i % 28 + 1),
        "invoice_line_ids": [Command.create({
            "product_id": products[(i + k) % len(products)].id,
            "quantity": k + 1, "price_unit": 10 * (k + 1)}) for k in range(4)],
    } for i in range(500)])
    moves.action_post()
admin = env.ref("base.user_admin")
logins = []
for i in range(16):
    login = f"bench{i:02}"
    if not env["res.users"].search([("login", "=", login)]):
        env["res.users"].with_context(no_reset_password=True).create({
            "name": login, "login": login, "password": "bench-local",
            "group_ids": [Command.set(admin.group_ids.ids)]})
    logins.append(login)


def spec(model):
    arch = etree.fromstring(env[model].with_user(admin).get_view(view_type="list")["arch"])
    out = {}
    for node in arch.iterchildren("field"):
        field = env[model]._fields[node.get("name")]
        out[field.name] = {"fields": {"display_name": {}}} if field.type == "many2one" else {}
    return out


lists = ["res.partner", "account.move", "account.move.line", "sale.order", "product.template"]
print("TARGETS" + json.dumps({
    "db": env.cr.dbname,
    "logins": logins, "password": "bench-local",
    "lists": [[m, spec(m)] for m in lists],
    "invoices": Move.search([("ref", "=like", "bench-%")], limit=40).ids,
    "lines": env["account.move.line"].search_count([("parent_state", "=", "posted")]),
}))
env.cr.commit()
