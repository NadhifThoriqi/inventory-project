"""Tes regresi untuk temuan pada laporan audit (T-xx, S-xx, R-xx)."""

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import FastAPI
from sqlmodel import select

from tests.conftest import A, I, T, ADMIN, PASSWORD, MakeStaff, uniq, new_client

INT4_MAX = 2_147_483_647


# ------------------------------------------------------------------ T-01, T-02, S-10
async def test_edit_profile_berhasil(make_staff: MakeStaff) -> None:          # T-01
    _, c = await make_staff()
    r = await c.patch(f"{A}/edit-profile", json={"name": "Nama Baru"})
    assert r.status_code == 200
    assert (await c.get(f"{A}/me")).json()["name"] == "Nama Baru"
    email_baru = f"{uniq('baru')}@contoh.com"
    assert (await c.patch(f"{A}/edit-profile", json={"email": email_baru})).status_code == 200
    assert (await c.get(f"{A}/me")).json()["email"] == email_baru


async def test_edit_profile_tolak_email_dipakai_dan_input_kosong(make_staff: MakeStaff) -> None:
    _, c = await make_staff()
    assert (await c.patch(f"{A}/edit-profile", json={"email": ADMIN["email"]})).status_code == 400
    assert (await c.patch(f"{A}/edit-profile", json={})).status_code == 400
    assert (await c.patch(f"{A}/edit-profile", json={"name": "   "})).status_code == 422


async def test_refresh_token_post_ok_get_405(make_staff: MakeStaff) -> None:   # T-02
    _, c = await make_staff()
    assert (await c.post(f"{A}/refresh_token")).status_code == 200
    assert (await c.get(f"{A}/refresh_token")).status_code == 405


async def test_ganti_password_mencabut_sesi_lain(app: FastAPI, make_staff: MakeStaff) -> None:   # S-10, T-08
    email, d1 = await make_staff()
    d2 = new_client(app)
    await d2.post(f"{A}/sign-in", json={"email": email, "password": PASSWORD})
    assert (await d2.get(f"{A}/me")).status_code == 200

    salah = await d1.post(f"{A}/change-password", json={"current_password": "Salah-123!", "new_password": "Baru-Kuat-1234!"})
    assert salah.status_code == 400
    lemah = await d1.post(f"{A}/change-password", json={"current_password": PASSWORD, "new_password": "lemah"})
    assert lemah.status_code == 422
    ok = await d1.post(f"{A}/change-password", json={"current_password": PASSWORD, "new_password": "Baru-Kuat-1234!"})
    assert ok.status_code == 200

    assert (await d1.get(f"{A}/me")).status_code == 200            # perangkat ini dapat cookie baru
    assert (await d2.get(f"{A}/me")).status_code == 401            # perangkat lain dicabut
    assert (await d2.post(f"{A}/refresh_token")).status_code == 401
    assert (await new_client(app).post(f"{A}/sign-in", json={"email": email, "password": PASSWORD})).status_code == 401
    assert (await new_client(app).post(f"{A}/sign-in", json={"email": email, "password": "Baru-Kuat-1234!"})).status_code == 200


async def test_login_kedua_tidak_mematikan_perangkat_pertama(app: FastAPI, make_staff: MakeStaff) -> None:   # T-08d
    email, d1 = await make_staff()
    await new_client(app).post(f"{A}/sign-in", json={"email": email, "password": PASSWORD})
    assert (await d1.get(f"{A}/me")).status_code == 200


# ------------------------------------------------------------------ T-03, T-04, S-12
async def test_signup_validasi_password_dan_nama(app: FastAPI) -> None:      # T-04, S-01
    c = new_client(app)
    base = {"email": f"{uniq('a')}@contoh.com"}
    assert (await c.post(f"{A}/sign-up", json={**base, "name": "B", "password": "Aa1!" + "x" * 70})).status_code == 422
    assert (await c.post(f"{A}/sign-up", json={**base, "name": "B", "password": "Aa1!" + "é" * 40})).status_code == 422
    assert (await c.post(f"{A}/sign-up", json={**base, "name": "   ", "password": PASSWORD})).status_code == 422
    assert (await c.post(f"{A}/sign-up", json={**base, "name": "A" * 5000, "password": PASSWORD})).status_code == 422


async def test_signup_respons_seragam_anti_enumerasi(app: FastAPI) -> None:  # S-12
    c = new_client(app)
    body = {"name": "Orang", "email": f"{uniq('dup')}@contoh.com", "password": PASSWORD}
    r1, r2 = await c.post(f"{A}/sign-up", json=body), await c.post(f"{A}/sign-up", json=body)
    assert r1.status_code == r2.status_code == 200
    assert r1.json() == r2.json()
    admin_email = await c.post(f"{A}/sign-up", json={**body, "email": ADMIN["email"]})
    assert admin_email.status_code == 200 and admin_email.json() == r1.json()


async def test_bcrypt_tidak_memblokir_event_loop(app: FastAPI, admin: httpx.AsyncClient) -> None:   # T-03
    lat: list[float] = []

    async def ping() -> None:
        for _ in range(10):
            s = time.perf_counter()
            await admin.get("/thorix-api/health")
            lat.append((time.perf_counter() - s) * 1000)
            await asyncio.sleep(0.02)

    async def login(i: int) -> None:
        await new_client(app).post(f"{A}/sign-in", json={"email": f"x{i}@contoh.com", "password": "Salah-123!"})

    await asyncio.gather(ping(), *[login(i) for i in range(8)])
    assert max(lat) < 500, f"/health tertahan {max(lat):.0f} ms saat banyak login"


# ------------------------------------------------------------------ S-07, S-08, S-11
async def test_lockout_login_membawa_retry_after(app: FastAPI) -> None:
    c = new_client(app)
    percobaan = [await c.post(f"{A}/sign-in", json={"email": ADMIN["email"], "password": "Salah-123!"}) for _ in range(6)]
    r = percobaan[-1]
    assert r.status_code == 429 and r.headers.get("retry-after")


async def test_batas_laju_per_akun_bukan_per_ip(make_staff: MakeStaff, item: dict[str, Any]) -> None:   # S-08c
    _, a = await make_staff()
    _, b = await make_staff()
    hasil = [(await a.post(f"{T}/", json={"item_id": item["id"], "type": "in", "quantity": 1})).status_code for _ in range(31)]
    assert hasil[-1] == 429 and hasil[0] == 200
    assert (await b.post(f"{T}/", json={"item_id": item["id"], "type": "in", "quantity": 1})).status_code == 200


async def test_respons_500_tetap_punya_header_keamanan(app: FastAPI) -> None:    # S-11
    r = await new_client(app).get("/thorix-api/boom")
    assert r.status_code == 500
    assert r.headers.get("x-frame-options") == "DENY" and r.headers.get("x-content-type-options") == "nosniff"


async def test_cors_origin_dan_method_benar(app: FastAPI) -> None:               # T-05
    c = new_client(app, headers={})
    for metode in ("POST", "PUT", "PATCH", "DELETE"):
        r = await c.options(f"{I}/", headers={"Origin": "http://localhost:8000", "Access-Control-Request-Method": metode,
                                              "Access-Control-Request-Headers": "content-type"})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://localhost:8000", metode
    asing = await c.options(f"{I}/", headers={"Origin": "https://jahat.example", "Access-Control-Request-Method": "POST"})
    assert asing.status_code == 400


async def test_batas_ukuran_body(app: FastAPI, admin: httpx.AsyncClient) -> None:                   # S-01
    r = await admin.post(f"{I}/", content=b"x" * 70000, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


async def test_health_dan_ready(app: FastAPI) -> None:                           # R-11
    c = new_client(app)
    h = await c.get("/thorix-api/health")
    assert h.status_code == 200 and "version" not in h.json()
    assert (await c.get("/thorix-api/ready")).json() == {"status": "ready"}


async def test_token_sembarang_ditolak_401(app: FastAPI) -> None:
    r = await new_client(app).get(f"{A}/me", headers={"Authorization": "Bearer abc.def.ghi"})
    assert r.status_code == 401


async def test_sign_out_membatalkan_token(app: FastAPI, make_staff: MakeStaff) -> None:
    _, c = await make_staff()
    token = c.cookies.get("access_token_inventory")
    assert (await new_client(app).get(f"{A}/me", headers={"Authorization": f"Bearer {token}"})).status_code == 200
    assert (await c.delete(f"{A}/sign-out")).status_code == 200
    assert (await new_client(app).get(f"{A}/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401


async def test_purge_blacklist(app: FastAPI) -> None:                            # R-01
    from backend.db import sessions
    from backend.models.auth import BlacklistToken
    from backend.services.auth import purge_blacklist
    lama, baru = uniq("lama"), uniq("baru")
    async with sessions.async_session_factory() as s:
        s.add(BlacklistToken(token=lama, blacklisted_at=datetime.now(timezone.utc) - timedelta(days=60)))
        s.add(BlacklistToken(token=baru, blacklisted_at=datetime.now(timezone.utc)))
        await s.commit()
        assert await purge_blacklist(s) >= 1
        assert await s.get(BlacklistToken, lama) is None
        assert await s.get(BlacklistToken, baru) is not None


# ------------------------------------------------------------------ T-06, T-08, R-06
async def test_admin_tidak_boleh_mengubah_diri_sendiri(admin: httpx.AsyncClient) -> None:   # T-06
    me = (await admin.get(f"{A}/me")).json()
    r = await admin.patch(f"{A}/edit-status", json={"user_id": me["id"], "status": "phk"})
    assert r.status_code == 400
    assert (await admin.get(f"{A}/me")).status_code == 200


async def test_ubah_status_mencabut_sesi_target(app: FastAPI, admin: httpx.AsyncClient, make_staff: MakeStaff) -> None:   # T-08
    email, c = await make_staff()
    uid = (await c.get(f"{A}/me")).json()["id"]
    assert (await admin.patch(f"{A}/edit-status", json={"user_id": uid, "status": "phk"})).status_code == 200
    assert (await c.get(f"{A}/me")).status_code == 401
    assert (await c.post(f"{A}/refresh_token")).status_code == 401
    assert (await new_client(app).post(f"{A}/sign-in", json={"email": email, "password": PASSWORD})).status_code == 403


async def test_verify_email_pesan_sesuai_nilai(admin: httpx.AsyncClient, make_staff: MakeStaff) -> None:    # R-03
    email, _ = await make_staff()
    r = await admin.post(f"{A}/verify-email", json={"email": email, "is_verified": False})
    assert "dicabut" in r.json()["message"]


async def test_daftar_akun_admin_memuat_status_dan_paginasi(admin: httpx.AsyncClient, make_staff: MakeStaff) -> None:   # R-06
    await make_staff(); await make_staff()
    r = await admin.get(f"{A}/show?data=all&limit=1")
    assert r.status_code == 200 and len(r.json()) == 1
    assert {"status", "is_verified"} <= set(r.json()[0])
    assert (await admin.get(f"{A}/show?data=all&limit=500")).status_code == 422


# ------------------------------------------------------------------ barang
async def test_validasi_barang(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:                    # S-01
    assert (await admin.post(f"{I}/", json={"sku": "", "name": "", "min_stock": 0})).status_code == 422
    assert (await admin.put(f"{I}/update/{item['id']}", json={"name": None})).status_code == 422
    assert (await admin.put(f"{I}/update/{item['id']}", json={"sku": ""})).status_code == 422
    assert (await admin.put(f"{I}/update/{item['id']}", json={"min_stock": None})).status_code == 422
    assert (await admin.put(f"{I}/update/{item['id']}", json={"min_stock": INT4_MAX + 1})).status_code == 422
    assert (await admin.put(f"{I}/update/{item['id']}", json={"description": None})).status_code == 200


async def test_sku_dinormalisasi(admin: httpx.AsyncClient) -> None:
    sku = uniq("sku").lower()
    r = await admin.post(f"{I}/", json={"sku": f"  {sku}  ", "name": "N", "min_stock": 0})
    assert r.json()["sku"] == sku.upper()
    dup = await admin.post(f"{I}/", json={"sku": sku.upper(), "name": "N2", "min_stock": 0})
    assert dup.status_code in (400, 409)


async def test_sku_ganda_bersamaan_tidak_500(admin: httpx.AsyncClient) -> None:             # S-02
    sku = uniq("RACE").upper()
    hasil = await asyncio.gather(*[admin.post(f"{I}/", json={"sku": sku, "name": "Balapan", "min_stock": 0}) for _ in range(2)])
    kode = sorted(r.status_code for r in hasil)
    assert 500 not in kode and kode.count(200) == 1


async def test_pencarian_barang_wildcard_dan_batas(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:      # S-05
    assert (await admin.post(f"{I}/search/", json={"search": "%"})).json() == []
    assert (await admin.post(f"{I}/search/", json={"search": "_"})).json() == []
    r = await admin.post(f"{I}/search/", json={"search": item["sku"][:6].lower()})
    assert any(x["id"] == item["id"] for x in r.json())
    assert len(r.json()) <= 100


async def test_hapus_barang_bertransaksi_409(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:       # T-07
    assert (await admin.post(f"{T}/", json={"item_id": item["id"], "type": "in", "quantity": 3})).status_code == 200
    r = await admin.delete(f"{I}/delete/{item['id']}")
    assert r.status_code == 409
    assert (await admin.get(f"{I}/detail/{item['id']}")).status_code == 200


async def test_hapus_barang_tanpa_transaksi_ok(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:
    r = await admin.delete(f"{I}/delete/{item['id']}")
    assert r.status_code == 200 and item["name"] in r.json()["message"]
    assert (await admin.get(f"{I}/detail/{item['id']}")).status_code == 404


# ------------------------------------------------------------------ transaksi
async def test_validasi_transaksi(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:                  # S-01
    base = {"item_id": item["id"]}
    assert (await admin.post(f"{T}/", json={**base, "type": "in", "quantity": 10**12})).status_code == 422
    assert (await admin.post(f"{T}/", json={**base, "type": "in", "quantity": 1, "notes": "N" * 600})).status_code == 422
    assert (await admin.post(f"{T}/", json={**base, "type": "out", "quantity": 5})).status_code == 400   # stok 0


async def test_stok_tidak_melewati_batas_int4(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:
    base = {"item_id": item["id"], "type": "in"}
    assert (await admin.post(f"{T}/", json={**base, "quantity": INT4_MAX - 5})).status_code == 200
    assert (await admin.post(f"{T}/", json={**base, "quantity": 10})).status_code == 400


async def test_idempotency_key_mencegah_transaksi_ganda(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:   # S-03
    kunci = uniq("key")
    body = {"item_id": item["id"], "type": "in", "quantity": 4, "notes": "klik ganda"}
    r1 = await admin.post(f"{T}/", json=body, headers={"Idempotency-Key": kunci})
    r2 = await admin.post(f"{T}/", json=body, headers={"Idempotency-Key": kunci})
    assert r1.status_code == r2.status_code == 200 and r1.json()["id"] == r2.json()["id"]
    assert (await admin.get(f"{I}/detail/{item['id']}")).json()["stock"] == 4
    r3 = await admin.post(f"{T}/", json=body, headers={"Idempotency-Key": uniq("key")})   # kunci lain = transaksi baru
    assert r3.json()["id"] != r1.json()["id"]


async def test_filter_transaksi(admin: httpx.AsyncClient, item: dict[str, Any]) -> None:                    # S-04
    await admin.post(f"{T}/", json={"item_id": item["id"], "type": "in", "quantity": 2})
    assert (await admin.get(f"{T}/?item_id=0")).json() == []
    sepi = await admin.post(f"{T}/search/", json={"sku": "TIDAK-ADA-" + uniq()})
    assert sepi.status_code == 200 and sepi.json() == []
    hari_ini = datetime.now(timezone.utc).date().isoformat()
    r = await admin.post(f"{T}/search/", json={"sku": item["sku"], "start_date": hari_ini, "end_date": hari_ini})
    assert r.status_code == 200 and len(r.json()) == 1
    assert (await admin.post(f"{T}/search/", json={"start_date": "2026-12-02", "end_date": "2026-12-01"})).status_code == 422


# ------------------------------------------------------------------ audit & halaman error
async def test_jejak_audit_tercatat(admin: httpx.AsyncClient) -> None:                      # R-07
    from backend.db import sessions
    from backend.models.audit import AuditLog
    sku = uniq("AUD").upper()
    it = (await admin.post(f"{I}/", json={"sku": sku, "name": "Audit", "min_stock": 0})).json()
    await admin.put(f"{I}/update/{it['id']}", json={"name": "Audit 2"})
    await admin.delete(f"{I}/delete/{it['id']}")
    async with sessions.async_session_factory() as s:
        rows = (await s.exec(select(AuditLog).where(AuditLog.entity == "item", AuditLog.entity_id == str(it["id"])))).all()
    assert [baris.action for baris in sorted(rows, key=lambda baris: baris.id or 0)] == ["item.create", "item.update", "item.delete"]


async def test_halaman_404_tombol_beranda_valid(app: FastAPI) -> None:           # R-04
    c = new_client(app, headers={"Accept": "text/html"})
    r = await c.get("/halaman-tidak-ada")
    assert r.status_code == 404
    assert 'href="/thorix/"' in r.text
    assert "/thorix/thorix-static/css/exceptions.css" in r.text
    assert (await c.get("/thorix/")).status_code == 200
