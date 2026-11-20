"""Quem chega no painel de admin.

Esconder o botão não é proteção: o que vale é o backend recusar. Estes testes
existem para que uma refatoração no header não passe a impressão de que o
painel continua protegido quando não está mais.
"""
import pytest
from bson import ObjectId

import main


def _login(client, fake_db, run, login):
    oid = ObjectId()
    run(fake_db.users.insert_one({"_id": oid, "login": login, "nome": "X"}))
    client.cookies.set(main._COOKIE, main._gerar_token(str(oid)))
    return client, str(oid)


class TestSomenteOAdmin:
    def test_admin_ve_o_link_e_entra(self, client, fake_db, run):
        c, _ = _login(client, fake_db, run, "marciano")
        assert 'href="/admin"' in c.get("/portal/").text
        assert c.get("/admin", follow_redirects=False).status_code == 200

    @pytest.mark.parametrize("login", ["stefani", "marciano2", "admin", "marcianocadore"])
    def test_qualquer_outro_login_e_recusado(self, client, fake_db, run, login):
        c, uid = _login(client, fake_db, run, login)
        assert 'href="/admin"' not in c.get("/portal/").text
        assert c.get("/admin", follow_redirects=False).status_code == 403

    @pytest.mark.parametrize("rota,payload", [
        ("/admin/toggle-pagamento", {"pago": True}),
        ("/admin/toggle-acesso",    {"ativo": True}),
        ("/admin/toggle-chat",      {"ativo": True}),
        ("/admin/assinatura",       {"acao": "renovar"}),
        ("/admin/chat-limite",      {"limite": 50}),
        ("/admin/ftp",              {"ftp": 320}),
    ])
    def test_api_do_painel_bloqueia_quem_nao_e_admin(self, client, fake_db, run, rota, payload):
        """A URL é adivinhável — a defesa tem que estar na rota, não na tela."""
        c, uid = _login(client, fake_db, run, "stefani")
        r = c.post(rota, json={"user_id": uid, **payload})
        assert r.status_code == 403

    def test_custo_de_ia_nao_vaza_para_atleta_comum(self, client, fake_db, run):
        c, _ = _login(client, fake_db, run, "stefani")
        assert c.get("/admin/custo-ia").status_code == 403

    def test_login_com_maiuscula_continua_sendo_o_admin(self, client, fake_db, run):
        """Painel e cortesia usam a mesma normalização: sem isso a conta teria
        acesso permanente e 403 no painel."""
        c, _ = _login(client, fake_db, run, "Marciano")
        assert c.get("/admin", follow_redirects=False).status_code == 200


class TestAssinaturaDoAdmin:
    def test_painel_recusa_alterar_a_assinatura_do_admin(self, client, fake_db, run):
        """Um clique errado ali trancaria o dono para fora da plataforma."""
        c, _ = _login(client, fake_db, run, "marciano")
        oid = ObjectId()
        run(fake_db.users.insert_one({"_id": oid, "login": "marciano_alvo"}))
        # o próprio admin é o alvo
        alvo = run(fake_db.users.find_one({"login": "marciano"}))

        r = c.post("/admin/assinatura",
                   json={"user_id": str(alvo["_id"]), "acao": "expirar"})
        assert r.status_code == 400
        assert "permanente" in r.json()["erro"]


class TestFTPPeloPainel:
    """O admin informa o FTP do atleta e os treinos passam a sair por ele."""

    def _semana(self, run, fake_db, uid):
        from datetime import timedelta
        from app.utils import hoje_local
        hoje = hoje_local()
        legenda = ("🎯 Alvo — Sem medidor (FC): Zona 1 <134 bpm\n"
                   "⚡ Com medidor (Watts): Zona 1 <165 · Zona 2 168-225 W")
        dia = lambda d: (hoje + timedelta(days=d)).isoformat()
        run(fake_db.semanas.insert_one({"user_id": uid, "semana_inicio": dia(-1), "treinos": [
            {"data": dia(-1), "tipo": "VO2MAX", "descricao": "4×4 min Z5.\n\n" + legenda},
            {"data": dia(1), "tipo": "Z2_LONGO", "descricao": "Base aeróbica Z2.\n\n" + legenda},
            {"data": dia(2), "tipo": "TEMPO", "descricao": "2×15 min Z3.\n\n" + legenda,
             "resultado": {"origem": "garmin"}},
        ]}))

    def test_admin_salva_e_a_legenda_dos_proximos_treinos_acompanha(self, client, fake_db, run):
        c, _ = _login(client, fake_db, run, "marciano")
        oid = ObjectId()
        run(fake_db.users.insert_one({"_id": oid, "login": "atleta", "ftp": 300}))
        self._semana(run, fake_db, str(oid))

        r = c.post("/admin/ftp", json={"user_id": str(oid), "ftp": 320})
        assert r.status_code == 200 and r.json()["ftp"] == 320

        u = run(fake_db.users.find_one({"_id": oid}))
        assert u["ftp"] == 320 and u["ftp_origem"] == "admin"

        ontem, amanha, feito = run(fake_db.semanas.find_one({"user_id": str(oid)}))["treinos"]
        # Z2 = 56-75% de 320
        assert "Zona 2 179-240 ·" in amanha["descricao"]
        assert amanha["descricao"].count("⚡ Com medidor") == 1
        assert amanha["descricao"].startswith("Base aeróbica Z2.")
        # o que já passou ou já foi feito fica como foi prescrito
        assert "Zona 2 168-225 W" in ontem["descricao"]
        assert "Zona 2 168-225 W" in feito["descricao"]

    def test_mostra_o_ftp_atual_no_cartao(self, client, fake_db, run):
        c, _ = _login(client, fake_db, run, "marciano")
        run(fake_db.users.insert_one({"_id": ObjectId(), "login": "atleta", "ftp": 287}))
        assert '"ftp": 287' in c.get("/admin").text

    @pytest.mark.parametrize("ftp", [20, 900, "320", True])
    def test_valor_fora_da_faixa_e_recusado(self, client, fake_db, run, ftp):
        c, _ = _login(client, fake_db, run, "marciano")
        oid = ObjectId()
        run(fake_db.users.insert_one({"_id": oid, "login": "atleta", "ftp": 300}))
        r = c.post("/admin/ftp", json={"user_id": str(oid), "ftp": ftp})
        assert r.status_code == 400
        assert run(fake_db.users.find_one({"_id": oid}))["ftp"] == 300

