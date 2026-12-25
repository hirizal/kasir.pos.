from datetime import datetime, timedelta, timezone
from fpdf import FPDF
import hashlib
import json
import textwrap
import pandas as pd
from sqlalchemy import text
import streamlit as st

st.set_page_config(
    page_title="Aplikasi Kasir POS",
    page_icon="🛒",
    layout="wide",
)

WIB = timezone(timedelta(hours=7))


def waktu_wib(fmt: str = "%d-%m-%Y %H:%M:%S") -> str:
    return datetime.now(WIB).strftime(fmt)


def hash_sandi(sandi: str) -> str:
    return hashlib.sha256(sandi.encode("utf-8")).hexdigest()


def data_awal_akun(nama_toko: str = "TOKO KASIR", pemilik: str = "Pemilik Toko") -> dict:
    return {
        "profil": {
            "nama_toko": nama_toko.strip() or "TOKO KASIR",
            "alamat": "",
            "no_telp": "",
            "nama_pemilik": pemilik.strip() or "Pemilik Toko",
        },
        "katalog": {},
        "barang_masuk": [],
        "order_list": [],
        "no_pesanan": 1,
        "riwayat_transaksi": [],
        "riwayat_hutang": [],
        "daftar_pelanggan": [
            {"ID": "PLG01", "Nama": "Pelanggan Umum", "No. HP": "-", "Alamat KTP": "-"},
        ],
    }


def normalisasi_akun(akun: dict, fallback_user: str) -> dict:
    if not isinstance(akun, dict):
        akun = data_awal_akun(fallback_user.upper(), "Pemilik Toko")

    profil_lama = akun.get("profil") if isinstance(akun.get("profil"), dict) else {}
    akun["profil"] = {
        "nama_toko": str(profil_lama.get("nama_toko") or fallback_user.upper()).strip() or "TOKO KASIR",
        "alamat": str(profil_lama.get("alamat") or "").strip(),
        "no_telp": str(profil_lama.get("no_telp") or "").strip(),
        "nama_pemilik": str(profil_lama.get("nama_pemilik") or "Pemilik Toko").strip() or "Pemilik Toko",
    }

    if not isinstance(akun.get("katalog"), dict):
        akun["katalog"] = {}
    for kode, info in akun["katalog"].items():
        if isinstance(info, dict):
            info.setdefault("nama", kode)
            info.setdefault("harga", 0)
            info.setdefault("warehouse", 0)
            info.setdefault("display", 0)

    for key, default_val in [
        ("barang_masuk", []),
        ("order_list", []),
        ("riwayat_transaksi", []),
        ("riwayat_hutang", []),
    ]:
        if not isinstance(akun.get(key), list):
            akun[key] = default_val

    if not isinstance(akun.get("no_pesanan"), int) or akun["no_pesanan"] < 1:
        akun["no_pesanan"] = 1

    if not isinstance(akun.get("daftar_pelanggan"), list) or not akun["daftar_pelanggan"]:
        akun["daftar_pelanggan"] = [
            {"ID": "PLG01", "Nama": "Pelanggan Umum", "No. HP": "-", "Alamat KTP": "-"}
        ]
    return akun


# ==========================================
# DATABASE MYSQL
# ==========================================
def get_db_conn():
    return st.connection("mysql", type="sql")


def init_db_default():
    conn = get_db_conn()
    with conn.session as s:
        s.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS users (
                    username VARCHAR(100) PRIMARY KEY,
                    password_hash VARCHAR(255) NOT NULL,
                    nama_toko VARCHAR(150) NOT NULL,
                    nama_pemilik VARCHAR(150) NOT NULL
                )
                """
            )
        )
        s.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS account_data (
                    username VARCHAR(100) PRIMARY KEY,
                    payload_json LONGTEXT NOT NULL
                )
                """
            )
        )
        jumlah = s.execute(text("SELECT COUNT(*) FROM users")).scalar()
        if jumlah == 0:
            awal = data_awal_akun("TOKO KASIR", "Pemilik Toko")
            s.execute(
                text(
                    "INSERT INTO users (username, password_hash, nama_toko, nama_pemilik) "
                    "VALUES (:u, :p, :t, :m)"
                ),
                {"u": "demo", "p": hash_sandi("1234"), "t": "TOKO KASIR", "m": "Pemilik Toko"},
            )
            s.execute(
                text("INSERT INTO account_data (username, payload_json) VALUES (:u, :j)"),
                {"u": "demo", "j": json.dumps(awal, ensure_ascii=False)},
            )
        s.commit()


def db_get_user(username: str):
    conn = get_db_conn()
    with conn.session as s:
        row = s.execute(
            text("SELECT username, password_hash, nama_toko, nama_pemilik FROM users WHERE username = :u"),
            {"u": username},
        ).fetchone()
    if not row:
        return None
    return {"username": row[0], "password_hash": row[1], "nama_toko": row[2], "nama_pemilik": row[3]}


def db_update_password(username: str, new_password: str) -> None:
    conn = get_db_conn()
    with conn.session as s:
        s.execute(
            text("UPDATE users SET password_hash = :p WHERE username = :u"),
            {"p": hash_sandi(new_password), "u": username},
        )
        s.commit()


def db_create_user(username: str, password: str, nama_toko: str, nama_pemilik: str) -> bool:
    if db_get_user(username) is not None:
        return False
    conn = get_db_conn()
    awal = data_awal_akun(nama_toko, nama_pemilik)
    with conn.session as s:
        s.execute(
            text(
                "INSERT INTO users (username, password_hash, nama_toko, nama_pemilik) "
                "VALUES (:u, :p, :t, :m)"
            ),
            {"u": username, "p": hash_sandi(password), "t": nama_toko, "m": nama_pemilik},
        )
        s.execute(
            text("INSERT INTO account_data (username, payload_json) VALUES (:u, :j)"),
            {"u": username, "j": json.dumps(awal, ensure_ascii=False)},
        )
        s.commit()
    return True


def db_load_account(username: str) -> dict:
    conn = get_db_conn()
    with conn.session as s:
        row = s.execute(
            text("SELECT payload_json FROM account_data WHERE username = :u"),
            {"u": username},
        ).fetchone()
    if row and row[0]:
        try:
            return normalisasi_akun(json.loads(row[0]), username)
        except Exception:
            pass
    u_info = db_get_user(username) or {}
    awal = data_awal_akun(u_info.get("nama_toko", username.upper()), u_info.get("nama_pemilik", "Pemilik Toko"))
    db_save_account(username, awal)
    return awal


def db_save_account(username: str, akun: dict) -> None:
    conn = get_db_conn()
    profil = akun.get("profil", {})
    with conn.session as s:
        s.execute(
            text("UPDATE users SET nama_toko = :t, nama_pemilik = :m WHERE username = :u"),
            {
                "t": profil.get("nama_toko", username.upper()),
                "m": profil.get("nama_pemilik", "Pemilik Toko"),
                "u": username,
            },
        )
        s.execute(
            text(
                """
                INSERT INTO account_data (username, payload_json)
                VALUES (:u, :j)
                ON DUPLICATE KEY UPDATE payload_json = VALUES(payload_json)
                """
            ),
            {"u": username, "j": json.dumps(akun, ensure_ascii=False)},
        )
        s.commit()


# ==========================================
# CSS AMAN DARI TOOLBAR ATAS & KOMPAK
# ==========================================
st.markdown(
    """
    <style>
        header[data-testid="stHeader"] {
            background: transparent;
            height: 2.5rem;
        }
        .block-container {
            max-width: 1120px;
            padding-top: 3.35rem;
            padding-bottom: 1.5rem;
            font-size: 0.78rem;
        }
        section[data-testid="stSidebar"] {
            width: 215px !important;
        }
        section[data-testid="stSidebar"] .block-container {
            padding-top: 1.2rem;
            font-size: 0.75rem;
        }
        .login-wrap {
            max-width: 390px;
            margin: 2.4rem auto 0.6rem auto;
            padding: 1.15rem 1.25rem;
            background: #ffffff;
            border: 1px solid #e2e8f0;
            border-radius: 10px;
        }
        .login-title { font-size: 0.95rem; font-weight: 700; color: #0f172a; margin: 0 0 0.15rem 0; }
        .login-sub { font-size: 0.72rem; color: #64748b; margin: 0 0 0.85rem 0; }
        .pos-header {
            background: #0f172a;
            color: #ffffff;
            padding: 0.45rem 0.7rem;
            border-radius: 7px;
            line-height: 1.2;
        }
        .pos-title { font-weight: 700; font-size: 0.85rem; margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .pos-sub { color: #cbd5e1; font-size: 0.66rem; margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .meta-box {
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 7px;
            padding: 0.35rem 0.55rem;
            line-height: 1.2;
        }
        .meta-lbl { font-size: 0.6rem; color: #64748b; font-weight: 700; text-transform: uppercase; }
        .meta-val { font-size: 0.76rem; color: #0f172a; font-weight: 700; white-space: nowrap; }
        .section-lbl {
            font-size: 0.7rem;
            font-weight: 700;
            color: #334155;
            text-transform: uppercase;
            letter-spacing: 0.25px;
            margin: 0.5rem 0 0.25rem 0;
        }
        .sum-box {
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            border-radius: 7px;
            padding: 0.38rem 0.58rem;
            line-height: 1.2;
        }
        .sum-lbl { font-size: 0.62rem; color: #64748b; font-weight: 700; text-transform: uppercase; }
        .sum-val { font-size: 0.88rem; color: #0f172a; font-weight: 700; white-space: nowrap; }
        [data-testid="stDataFrame"] th {
            white-space: normal !important;
            line-height: 1.15 !important;
            font-size: 0.72rem !important;
        }
        [data-testid="stDataFrame"] td { font-size: 0.74rem !important; }
        label, .stMarkdown p { font-size: 0.76rem; }
        .stButton button, .stDownloadButton button {
            font-size: 0.76rem !important;
            padding: 0.28rem 0.55rem !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def status_stok(qty_display: int) -> str:
    if qty_display <= 0:
        return "KOSONG"
    if qty_display <= 3:
        return "MENIPIS"
    return "TERSEDIA"


def buat_teks_nota(nota: dict, profil: dict) -> str:
    w = 42
    lines = ["=" * w, (profil.get("nama_toko") or "TOKO KASIR").upper()[:w].center(w)]
    if profil.get("alamat"):
        lines.extend(b.center(w) for b in textwrap.wrap(profil["alamat"], width=w))
    if profil.get("no_telp"):
        lines.append(f"Telp: {profil['no_telp']}".center(w))
    lines.extend(
        [
            "BUKTI NOTA PEMBAYARAN".center(w),
            "=" * w,
            f"No. INV   : {nota['no_pesanan']}",
            f"Tanggal   : {nota['tanggal']}",
            f"Pelanggan : {nota['pelanggan'][:29]}",
            f"Metode    : {nota.get('metode_bayar', 'Cash')}",
            "-" * w,
            f"{'Item':<17} {'Qty':>3} {'Harga':>9} {'Jumlah':>10}",
            "-" * w,
        ]
    )
    for it in nota["items"]:
        harga = int(it.get("Harga/Pcs", 0))
        jml = int(it.get("Jumlah Harga", harga * int(it["QTY"])))
        lines.append(f"{it['Nama Barang'][:17]:<17} {int(it['QTY']):>3} {harga:>9,.0f} {jml:>10,.0f}")

    lines.extend(
        [
            "-" * w,
            f"{'TOTAL BARANG':<22}: Rp {int(nota.get('total_barang', nota['total'])):>14,.0f}",
        ]
    )
    ppn_pct = float(nota.get("ppn_persen", 0))
    ppn_nom = int(nota.get("ppn_nominal", 0))
    if ppn_pct > 0 or ppn_nom > 0:
        label_ppn = f"PPN ({ppn_pct:g}%)"
        lines.append(f"{label_ppn:<22}: Rp {ppn_nom:>14,.0f}")

    for b in nota.get("biaya_lain_items") or []:
        nom_b = int(b.get("Nominal", 0))
        if nom_b != 0:
            label_b = str(b.get("Keterangan Biaya") or "Biaya")[:22]
            lines.append(f"{label_b:<22}: Rp {nom_b:>14,.0f}")

    lines.extend(
        [
            "-" * w,
            f"{'GRAND TOTAL':<22}: Rp {int(nota['total']):>14,.0f}",
            f"{'DIBAYAR':<22}: Rp {int(nota['tunai']):>14,.0f}",
        ]
    )
    if nota.get("metode_bayar") == "Hutang":
        lines.append(f"{'SISA HUTANG':<22}: Rp {int(nota.get('sisa_hutang', 0)):>14,.0f}")
    else:
        lines.append(f"{'UANG KEMBALI':<22}: Rp {int(nota.get('kembali', 0)):>14,.0f}")
    lines.extend(["=" * w, "Terima kasih telah berbelanja!".center(w), "=" * w])
    return "\n".join(lines)


def buat_pdf_nota(teks_nota: str) -> bytes:
    baris = teks_nota.splitlines()
    tinggi = max(65.0, len(baris) * 3.8 + 12.0)
    pdf = FPDF(orientation="P", unit="mm", format=(80, tinggi))
    pdf.set_margins(4, 6, 4)
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()
    pdf.set_font("Courier", size=7.2)
    for b in baris:
        pdf.cell(0, 3.8, text=b, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


# ==========================================
# STATE & AUTH
# ==========================================
st.session_state.setdefault("logged_in_user", None)
st.session_state.setdefault("order_editor_version", 0)
st.session_state.setdefault("nota_terakhir", None)

if st.session_state.logged_in_user is None:
    _, col_mid, _ = st.columns([1, 1.35, 1])
    with col_mid:
        st.markdown(
            '<div class="login-wrap"><p class="login-title">Kasir POS</p><p class="login-sub">Masuk ke akun toko Anda</p>',
            unsafe_allow_html=True,
        )
        t1, t2 = st.tabs(["Masuk", "Daftar"])
        with t1:
            with st.form("login_form"):
                u = st.text_input("Username", placeholder="demo").strip().lower()
                p = st.text_input("Kata Sandi", type="password", placeholder="••••")
                if st.form_submit_button("Masuk", type="primary", use_container_width=True):
                    rec = db_get_user(u)
                    if rec and rec["password_hash"] == hash_sandi(p):
                        st.session_state.logged_in_user = u
                        st.session_state.akun_aktif = db_load_account(u)
                        st.rerun()
                    st.error("Username atau kata sandi salah.")
            st.caption("Demo: `demo` / `1234`")
        with t2:
            with st.form("reg_form"):
                u = st.text_input("Username Baru").strip().lower()
                toko = st.text_input("Nama Toko").strip()
                pemilik = st.text_input("Nama Pemilik").strip()
                p = st.text_input("Kata Sandi (min. 3)", type="password")
                if st.form_submit_button("Daftar & Masuk", type="primary", use_container_width=True):
                    if not u or len(p) < 3:
                        st.error("Lengkapi username dan sandi.")
                    elif not db_create_user(u, p, toko or u.upper(), pemilik or "Pemilik Toko"):
                        st.error("Username sudah dipakai.")
                    else:
                        st.session_state.logged_in_user = u
                        st.session_state.akun_aktif = db_load_account(u)
                        st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)
    st.stop()

active_user = st.session_state.logged_in_user
if "akun_aktif" not in st.session_state or st.session_state.get("akun_user") != active_user:
    st.session_state.akun_aktif = db_load_account(active_user)
    st.session_state.akun_user = active_user

akun = normalisasi_akun(st.session_state.akun_aktif, active_user)
profil = akun["profil"]

# ==========================================
# SIDEBAR
# ==========================================
st.sidebar.markdown("**MENU APLIKASI**")
st.sidebar.caption(f"`{active_user}` · {profil['nama_toko']}")
menu = st.sidebar.radio(
    "Navigasi",
    [
        "Kasir Utama",
        "Stok Penyimpanan",
        "Daftar Barang Masuk",
        "Riwayat Transaksi",
        "Riwayat Hutang Pelanggan",
        "Daftar Pelanggan",
        "Profil Toko",
        "Database & Backup",
    ],
    label_visibility="collapsed",
)

total_disp = sum(int(v.get("display", 0)) for v in akun["katalog"].values())
total_wh = sum(int(v.get("warehouse", 0)) for v in akun["katalog"].values())
total_hutang = sum(int(h.get("Sisa Hutang", 0)) for h in akun["riwayat_hutang"])
st.sidebar.divider()
st.sidebar.caption(f"Display: **{total_disp}** · WH: **{total_wh}**")
st.sidebar.caption(f"Hutang: **Rp {total_hutang:,.0f}**")
if st.sidebar.button("Keluar", use_container_width=True):
    st.session_state.logged_in_user = None
    st.session_state.pop("akun_aktif", None)
    st.session_state.nota_terakhir = None
    st.rerun()

# ==========================================
# 1. KASIR UTAMA
# ==========================================
if menu == "Kasir Utama":
    kode_inv = f"INV-{int(akun['no_pesanan']):04d}"
    waktu_now = waktu_wib()

    h1, h2, h3, h4 = st.columns([2.9, 1.5, 2.5, 3.1], vertical_alignment="center")
    with h1:
        st.markdown(
            f'<div class="pos-header"><p class="pos-title">{profil["nama_toko"]}</p><p class="pos-sub">{profil["nama_pemilik"]}</p></div>',
            unsafe_allow_html=True,
        )
    with h2:
        st.markdown(
            f'<div class="meta-box"><div class="meta-lbl">No. Invoice</div><div class="meta-val">{kode_inv}</div></div>',
            unsafe_allow_html=True,
        )
    with h3:
        st.markdown(
            f'<div class="meta-box"><div class="meta-lbl">Waktu WIB</div><div class="meta-val">{waktu_now}</div></div>',
            unsafe_allow_html=True,
        )
    with h4:
        opsi_plg = [f"{p['ID']} - {p['Nama']}" for p in akun["daftar_pelanggan"]]
        pelanggan = st.selectbox("Pelanggan", opsi_plg, label_visibility="collapsed")

    if st.session_state.nota_terakhir:
        nota = st.session_state.nota_terakhir
        teks = buat_teks_nota(nota, profil)
        with st.expander(f"Nota {nota['no_pesanan']}", expanded=True):
            st.code(teks, language="text")
            c_pdf, c_cls = st.columns([2, 1])
            c_pdf.download_button(
                "Unduh PDF",
                buat_pdf_nota(teks),
                file_name=f"{nota['no_pesanan']}.pdf",
                mime="application/pdf",
                type="primary",
                use_container_width=True,
            )
            if c_cls.button("Tutup", use_container_width=True):
                st.session_state.nota_terakhir = None
                st.rerun()

    # --- 1. INPUT BARANG ---
    st.markdown('<div class="section-lbl">1. Input Barang</div>', unsafe_allow_html=True)
    if akun["katalog"]:
        plu_keys = list(akun["katalog"].keys())
        nama_to_plu = {v["nama"]: k for k, v in akun["katalog"].items()}
        nama_list = list(nama_to_plu.keys())
        if st.session_state.get("selected_plu") not in akun["katalog"]:
            st.session_state.selected_plu = plu_keys[0]

        plu_aktif = st.session_state.selected_plu
        info_aktif = akun["katalog"][plu_aktif]
        qty_order = sum(int(it["QTY"]) for it in akun["order_list"] if it["Kode PLU"] == plu_aktif)
        sisa_disp = max(0, int(info_aktif.get("display", 0)) - qty_order)

        i1, i2, i3, i4, i5 = st.columns([3.0, 1.6, 1.8, 1.4, 2.2], vertical_alignment="bottom")
        with i1:
            nama_sel = st.selectbox("Nama Barang", nama_list, index=nama_list.index(info_aktif["nama"]))
            plu_aktif = nama_to_plu[nama_sel]
            st.session_state.selected_plu = plu_aktif
            info_aktif = akun["katalog"][plu_aktif]
        with i2:
            plu_sel = st.selectbox("Kode PLU", plu_keys, index=plu_keys.index(plu_aktif))
            if plu_sel != plu_aktif:
                st.session_state.selected_plu = plu_sel
                st.rerun()
        with i3:
            harga_in = st.number_input("Harga/Pcs (Rp)", min_value=0, value=int(info_aktif["harga"]), step=500)
        with i4:
            qty_in = st.number_input(
                f"QTY (Max {max(1, sisa_disp)})",
                min_value=1,
                max_value=max(1, sisa_disp),
                value=1,
                disabled=(sisa_disp <= 0),
            )
        with i5:
            st.caption(f"Display: **{sisa_disp}** ({status_stok(sisa_disp)})")
            if st.button("+ Tambah", type="primary", use_container_width=True, disabled=(sisa_disp <= 0)):
                found = False
                for it in akun["order_list"]:
                    if it["Kode PLU"] == plu_aktif:
                        it["QTY"] += int(qty_in)
                        it["Harga/Pcs"] = int(harga_in)
                        it["Jumlah Harga"] = it["QTY"] * it["Harga/Pcs"]
                        found = True
                        break
                if not found:
                    akun["order_list"].append(
                        {
                            "Kode PLU": plu_aktif,
                            "Nama Barang": info_aktif["nama"],
                            "QTY": int(qty_in),
                            "Harga/Pcs": int(harga_in),
                            "Jumlah Harga": int(qty_in) * int(harga_in),
                        }
                    )
                db_save_account(active_user, akun)
                st.session_state.order_editor_version += 1
                st.rerun()
    else:
        st.info("Katalog kosong. Tambahkan barang di **Daftar Barang Masuk**.")

    # --- 2. DAFTAR ORDER ---
    st.markdown('<div class="section-lbl">2. Daftar Order</div>', unsafe_allow_html=True)
    if akun["order_list"]:
        df_order = pd.DataFrame(
            [
                {
                    "No": i + 1,
                    "PLU": it["Kode PLU"],
                    "Nama Barang": it["Nama Barang"],
                    "QTY": int(it["QTY"]),
                    "Harga/Pcs": int(it.get("Harga/Pcs", 0)),
                    "Jumlah": int(it.get("Jumlah Harga", int(it["QTY"]) * int(it.get("Harga/Pcs", 0)))),
                }
                for i, it in enumerate(akun["order_list"])
            ]
        )
        edited = st.data_editor(
            df_order,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            disabled=["No", "PLU", "Nama Barang", "Jumlah"],
            height=min(180, max(100, 36 + len(df_order) * 32)),
            column_config={
                "No": st.column_config.NumberColumn("No", width=46, format="%d"),
                "PLU": st.column_config.TextColumn("PLU", width=88),
                "Nama Barang": st.column_config.TextColumn("Nama Barang", width=290),
                "QTY": st.column_config.NumberColumn("QTY", min_value=1, step=1, width=68, format="%d"),
                "Harga/Pcs": st.column_config.NumberColumn("Harga/Pcs", min_value=0, step=500, width=115, format="Rp %d"),
                "Jumlah": st.column_config.NumberColumn("Jumlah", width=125, format="Rp %d"),
            },
            key=f"ord_{active_user}_{st.session_state.order_editor_version}",
        )
        new_order = []
        changed = False
        for idx, r in edited.iterrows():
            plu = str(r.get("PLU") or "").strip()
            if not plu:
                changed = True
                continue
            old = akun["order_list"][idx] if idx < len(akun["order_list"]) else None
            max_d = int(akun["katalog"].get(plu, {}).get("display", 999999))
            q = max(1, min(int(pd.to_numeric(r.get("QTY"), errors="coerce") or 1), max(1, max_d)))
            h = max(0, int(pd.to_numeric(r.get("Harga/Pcs"), errors="coerce") or 0))
            jml = q * h
            if (
                not old
                or q != int(old["QTY"])
                or h != int(old.get("Harga/Pcs", 0))
                or jml != int(old.get("Jumlah Harga", 0))
            ):
                changed = True
            new_order.append(
                {
                    "Kode PLU": plu,
                    "Nama Barang": str(r.get("Nama Barang") or plu),
                    "QTY": q,
                    "Harga/Pcs": h,
                    "Jumlah Harga": jml,
                }
            )
        if len(new_order) != len(akun["order_list"]):
            changed = True
        if changed:
            akun["order_list"] = new_order
            db_save_account(active_user, akun)
            st.session_state.order_editor_version += 1
            st.rerun()
    else:
        st.info("Belum ada item di daftar order.")

    total_barang = sum(int(x.get("Jumlah Harga", 0)) for x in akun["order_list"])

    # --- 3. PPN, BIAYA LAIN-LAIN & PEMBAYARAN ---
    st.markdown('<div class="section-lbl">3. PPN, Biaya Lain-Lain &amp; Pembayaran</div>', unsafe_allow_html=True)
    k_left, k_right = st.columns([5.4, 4.6], gap="small")

    with k_left:
        p_in, p_tbl = st.columns([1.0, 2.2], vertical_alignment="center")
        ppn_pct = p_in.number_input("PPN (%)", min_value=0.0, max_value=100.0, value=0.0, step=0.5, format="%.2f")
        ppn_nom = int(round(total_barang * (ppn_pct / 100.0)))
        sub_ppn = total_barang + ppn_nom
        p_tbl.dataframe(
            pd.DataFrame(
                [
                    {"Keterangan": "Total Barang", "Nominal": total_barang},
                    {"Keterangan": f"PPN ({ppn_pct:g}%)", "Nominal": ppn_nom},
                    {"Keterangan": "Subtotal + PPN", "Nominal": sub_ppn},
                ]
            ),
            use_container_width=True,
            hide_index=True,
            height=98,
            column_config={"Nominal": st.column_config.NumberColumn("Nominal", format="Rp %d")},
        )

        if "biaya_lain_df" not in st.session_state:
            st.session_state.biaya_lain_df = pd.DataFrame(
                [{"Keterangan Biaya": "Ongkir", "Nominal": 0}, {"Keterangan Biaya": "Biaya Tambahan", "Nominal": 0}]
            )
        ed_biaya = st.data_editor(
            st.session_state.biaya_lain_df,
            use_container_width=True,
            hide_index=True,
            num_rows="dynamic",
            height=98,
            column_config={"Nominal": st.column_config.NumberColumn("Nominal", min_value=0, step=500, format="Rp %d")},
            key=f"biaya_{active_user}_{st.session_state.order_editor_version}",
        )
        ed_biaya["Nominal"] = pd.to_numeric(ed_biaya["Nominal"], errors="coerce").fillna(0).astype(int)
        st.session_state.biaya_lain_df = ed_biaya.copy()
        biaya_items = [
            {"Keterangan Biaya": str(r.get("Keterangan Biaya") or "Biaya").strip(), "Nominal": int(r.get("Nominal") or 0)}
            for _, r in ed_biaya.iterrows()
        ]
        grand_total = sub_ppn + sum(b["Nominal"] for b in biaya_items)

    with k_right:
        m1, m2 = st.columns(2)
        m1.markdown(
            f'<div class="sum-box"><div class="sum-lbl">Grand Total</div><div class="sum-val">Rp {grand_total:,.0f}</div></div>',
            unsafe_allow_html=True,
        )
        metode = m2.selectbox("Jenis Pembayaran", ["Cash", "Transfer / QRIS", "Hutang"])

        t1, t2 = st.columns(2)
        tunai = t1.number_input("Uang Tunai / DP (Rp)", min_value=0, value=0, step=1000)
        if metode == "Hutang":
            sisa_h = max(0, grand_total - int(tunai))
            kembali = 0
            t2.markdown(
                f'<div class="sum-box"><div class="sum-lbl">Sisa Hutang</div><div class="sum-val">Rp {sisa_h:,.0f}</div></div>',
                unsafe_allow_html=True,
            )
        else:
            sisa_h = 0
            kembali = int(tunai) - grand_total
            t2.markdown(
                f'<div class="sum-box"><div class="sum-lbl">Uang Kembali</div><div class="sum-val">Rp {kembali:,.0f}</div></div>',
                unsafe_allow_html=True,
            )

        b1, b2 = st.columns(2)
        if b1.button("Proses Bayar", type="primary", use_container_width=True, disabled=(not akun["order_list"])):
            if metode != "Hutang" and int(tunai) < grand_total:
                st.error("Uang bayar kurang dari Grand Total.")
            else:
                for it in akun["order_list"]:
                    kode = it["Kode PLU"]
                    if kode in akun["katalog"]:
                        akun["katalog"][kode]["display"] = max(
                            0, int(akun["katalog"][kode].get("display", 0)) - int(it["QTY"])
                        )
                nota_baru = {
                    "no_pesanan": kode_inv,
                    "tanggal": waktu_now,
                    "pelanggan": pelanggan,
                    "metode_bayar": metode,
                    "items": list(akun["order_list"]),
                    "total_barang": total_barang,
                    "ppn_persen": ppn_pct,
                    "ppn_nominal": ppn_nom,
                    "biaya_lain_items": biaya_items,
                    "total": grand_total,
                    "tunai": int(tunai),
                    "kembali": max(0, kembali),
                    "sisa_hutang": sisa_h,
                }
                akun["riwayat_transaksi"].insert(0, nota_baru)
                if metode == "Hutang" and sisa_h > 0:
                    akun["riwayat_hutang"].insert(
                        0,
                        {
                            "No. INV": kode_inv,
                            "Tanggal": waktu_now,
                            "Pelanggan": pelanggan,
                            "Grand Total": grand_total,
                            "Sudah Bayar": int(tunai),
                            "Sisa Hutang": sisa_h,
                        },
                    )
                akun["order_list"] = []
                akun["no_pesanan"] += 1
                st.session_state.nota_terakhir = nota_baru
                st.session_state.order_editor_version += 1
                db_save_account(active_user, akun)
                st.rerun()
        if b2.button("Kosongkan", use_container_width=True, disabled=(not akun["order_list"])):
            akun["order_list"] = []
            st.session_state.order_editor_version += 1
            db_save_account(active_user, akun)
            st.rerun()

# ==========================================
# 2. STOK PENYIMPANAN
# ==========================================
elif menu == "Stok Penyimpanan":
    st.markdown("**Stok Penyimpanan**")
    rows = [
        {
            "PLU": k,
            "Nama Barang": v.get("nama", k),
            "Harga/Pcs": int(v.get("harga", 0)),
            "Warehouse": int(v.get("warehouse", 0)),
            "Display": int(v.get("display", 0)),
            "Status": status_stok(int(v.get("display", 0))),
        }
        for k, v in akun["katalog"].items()
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    if akun["katalog"]:
        with st.form("transfer_wh_disp"):
            c1, c2, c3 = st.columns([3, 2, 2])
            kode_tr = c1.selectbox(
                "Barang",
                list(akun["katalog"].keys()),
                format_func=lambda k: f"{k} - {akun['katalog'][k]['nama']}",
            )
            max_wh = int(akun["katalog"][kode_tr].get("warehouse", 0))
            qty_tr = c2.number_input("Pindah ke Display", min_value=0, max_value=max(0, max_wh), value=min(1, max_wh))
            if c3.form_submit_button("Transfer", type="primary", use_container_width=True) and qty_tr > 0:
                akun["katalog"][kode_tr]["warehouse"] = max_wh - int(qty_tr)
                akun["katalog"][kode_tr]["display"] = int(akun["katalog"][kode_tr].get("display", 0)) + int(qty_tr)
                db_save_account(active_user, akun)
                st.rerun()

# ==========================================
# 3. DAFTAR BARANG MASUK
# ==========================================
elif menu == "Daftar Barang Masuk":
    st.markdown("**Daftar Barang Masuk**")
    with st.form("form_masuk"):
        c1, c2, c3 = st.columns(3)
        plu = c1.text_input("Kode PLU").strip()
        nama = c1.text_input("Nama Barang").strip()
        harga = c2.number_input("Harga/Pcs (Rp)", min_value=0, value=1000, step=500)
        lokasi = c2.selectbox("Lokasi", ["Warehouse", "Display"])
        qty = c3.number_input("QTY Masuk", min_value=1, value=10)
        if c3.form_submit_button("+ Simpan", type="primary", use_container_width=True) and plu and nama:
            item = akun["katalog"].setdefault(plu, {"nama": nama, "harga": int(harga), "warehouse": 0, "display": 0})
            item["nama"], item["harga"] = nama, int(harga)
            item["warehouse" if lokasi == "Warehouse" else "display"] += int(qty)
            akun["barang_masuk"].insert(0, {"Waktu": waktu_wib(), "PLU": plu, "Nama": nama, "Lokasi": lokasi, "QTY": int(qty)})
            db_save_account(active_user, akun)
            st.rerun()
    if akun["barang_masuk"]:
        st.dataframe(pd.DataFrame(akun["barang_masuk"]), use_container_width=True, hide_index=True)

# ==========================================
# 4. RIWAYAT TRANSAKSI
# ==========================================
elif menu == "Riwayat Transaksi":
    st.markdown("**Riwayat Transaksi**")
    q = st.text_input("Cari Invoice / Pelanggan").strip().lower()
    tx = [
        t
        for t in akun["riwayat_transaksi"]
        if not q or q in t["no_pesanan"].lower() or q in t["pelanggan"].lower()
    ]
    st.caption(f"Total Omzet: **Rp {sum(int(t.get('total', 0)) for t in tx):,.0f}**")
    if tx:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "No. INV": t["no_pesanan"],
                        "Tanggal": t["tanggal"],
                        "Pelanggan": t["pelanggan"],
                        "Metode": t.get("metode_bayar", "Cash"),
                        "Total": int(t.get("total", 0)),
                    }
                    for t in tx
                ]
            ),
            use_container_width=True,
            hide_index=True,
        )
        inv = st.selectbox("Nota", [t["no_pesanan"] for t in tx])
        nota = next(t for t in tx if t["no_pesanan"] == inv)
        teks = buat_teks_nota(nota, profil)
        st.code(teks, language="text")
        st.download_button("Unduh PDF", buat_pdf_nota(teks), file_name=f"{inv}.pdf", mime="application/pdf")

# ==========================================
# 5. RIWAYAT HUTANG PELANGGAN
# ==========================================
elif menu == "Riwayat Hutang Pelanggan":
    st.markdown("**Riwayat Hutang Pelanggan**")
    if akun["riwayat_hutang"]:
        st.dataframe(pd.DataFrame(akun["riwayat_hutang"]), use_container_width=True, hide_index=True)
        aktif = [i for i, h in enumerate(akun["riwayat_hutang"]) if int(h.get("Sisa Hutang", 0)) > 0]
        if aktif:
            with st.form("cicil_hutang"):
                idx = st.selectbox(
                    "Tagihan",
                    aktif,
                    format_func=lambda i: (
                        f"{akun['riwayat_hutang'][i]['No. INV']} - "
                        f"{akun['riwayat_hutang'][i]['Pelanggan']} "
                        f"(Sisa: Rp {akun['riwayat_hutang'][i]['Sisa Hutang']:,.0f})"
                    ),
                )
                sisa = int(akun["riwayat_hutang"][idx]["Sisa Hutang"])
                bayar = st.number_input("Nominal Bayar", min_value=0, max_value=sisa, value=sisa, step=1000)
                if st.form_submit_button("Catat Pembayaran", type="primary"):
                    akun["riwayat_hutang"][idx]["Sudah Bayar"] += int(bayar)
                    akun["riwayat_hutang"][idx]["Sisa Hutang"] = max(0, sisa - int(bayar))
                    db_save_account(active_user, akun)
                    st.rerun()
    else:
        st.info("Tidak ada hutang.")

# ==========================================
# 6. DAFTAR PELANGGAN
# ==========================================
elif menu == "Daftar Pelanggan":
    st.markdown("**Daftar Pelanggan**")
    with st.form("add_plg"):
        c1, c2, c3, c4 = st.columns(4)
        pid = c1.text_input("ID", value=f"PLG{len(akun['daftar_pelanggan'])+1:02d}").strip()
        pnm = c2.text_input("Nama").strip()
        php = c3.text_input("No. HP", value="-").strip()
        pal = c4.text_input("Alamat KTP", value="-").strip()
        if st.form_submit_button("+ Tambah", type="primary") and pnm:
            akun["daftar_pelanggan"].append({"ID": pid or "PLG", "Nama": pnm, "No. HP": php, "Alamat KTP": pal})
            db_save_account(active_user, akun)
            st.rerun()
    st.dataframe(pd.DataFrame(akun["daftar_pelanggan"]), use_container_width=True, hide_index=True)

# ==========================================
# 7. PROFIL TOKO
# ==========================================
elif menu == "Profil Toko":
    st.markdown("**Profil Toko**")
    with st.form("prof_form"):
        nt = st.text_input("Nama Toko", value=profil["nama_toko"])
        pm = st.text_input("Nama Pemilik", value=profil["nama_pemilik"])
        tp = st.text_input("No. Telepon", value=profil["no_telp"])
        al = st.text_area("Alamat", value=profil["alamat"])
        if st.form_submit_button("Simpan", type="primary"):
            akun["profil"] = {
                "nama_toko": nt.strip() or "TOKO KASIR",
                "nama_pemilik": pm.strip() or "Pemilik Toko",
                "no_telp": tp.strip(),
                "alamat": al.strip(),
            }
            db_save_account(active_user, akun)
            st.success("Tersimpan.")
            st.rerun()
    with st.form("pwd_form"):
        pw = st.text_input("Sandi Baru", type="password")
        if st.form_submit_button("Ganti Sandi") and len(pw) >= 3:
            db_update_password(active_user, pw)
            st.success("Sandi diperbarui.")

# ==========================================
# 8. DATABASE & BACKUP
# ==========================================
elif menu == "Database & Backup":
    st.markdown("**Database & Backup**")
    st.download_button(
        "Backup JSON",
        json.dumps(akun, ensure_ascii=False, indent=2),
        file_name=f"backup_{active_user}.json",
        mime="application/json",
    )
    up = st.file_uploader("Restore JSON", type=["json"])
    if up and st.button("Pulihkan", type="primary"):
        restored = normalisasi_akun(json.load(up), active_user)
        akun.clear()
        akun.update(restored)
        db_save_account(active_user, akun)
        st.rerun()
    st.divider()
    ok = st.checkbox("Konfirmasi reset semua data akun")
    if st.button("Reset Akun", disabled=not ok):
        awal = data_awal_akun(profil["nama_toko"], profil["nama_pemilik"])
        akun.clear()
        akun.update(awal)
        db_save_account(active_user, akun)
        st.rerun()
