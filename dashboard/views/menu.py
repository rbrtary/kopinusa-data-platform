import plotly.express as px
import streamlit as st

import lib

lib.page_header("🍽️ Menu Engineering", "BQ4 · Menu mana yang menjadi andalan dan mana yang membebani?", "Diagnostik")
st.caption("Matriks Kasavana & Smith (1982) per kategori: **popularitas** = porsi qty (menu mix) dibanding ambang 70% × "
           "1/jumlah menu; **kontribusi** = harga jual rata-rata per unit dibanding rata-rata tertimbang kategori "
           "(data HPP tidak tersedia, jadi harga jual dipakai sebagai proksi).")

ACTIONS = {
    "Star": "Pertahankan kualitas dan posisi di menu; jadikan wajah promosi.",
    "Plowhorse": "Laris tetapi kontribusi rendah: uji kenaikan harga kecil atau paket bundling.",
    "Puzzle": "Kontribusi tinggi tetapi kurang laku: tingkatkan visibilitas (rekomendasi kasir, foto menu).",
    "Dog": "Kurang laku dan kontribusi rendah: evaluasi resep/harga atau pertimbangkan dihapus.",
}

with lib.guarded("menu engineering (mart.menu_engineering)"):
    me = lib.query("SELECT * FROM mart.menu_engineering")
    if me.empty:
        st.info("Belum ada data.")
        st.stop()
    outlets = sorted(me.outlet_code.unique(), key=lambda c: (c != "ALL", c))
    c1, c2 = st.columns(2)
    o = c1.selectbox("Gerai", outlets, format_func=lib.outlet_name)
    cat = c2.radio("Kategori", ["Kopi", "Non-Kopi", "Makanan"], horizontal=True)
    d = me[(me.outlet_code == o) & (me.category == cat)].copy()
    d["popularitas"] = d.menu_mix / d.popularity_threshold
    d["kontribusi"] = d.avg_unit_price / d.category_avg_price

    fig = px.scatter(d, x="popularitas", y="kontribusi", size="qty", color="menu_class", text="display_name",
                     color_discrete_map=lib.CLASS_COLORS, size_max=40,
                     hover_data={"qty": ":,", "avg_unit_price": ":,.0f", "revenue": ":,.0f", "popularitas": ":.2f",
                                 "kontribusi": ":.2f"},
                     labels={"popularitas": "Popularitas (× ambang)", "kontribusi": "Kontribusi (× rata-rata kategori)",
                             "menu_class": "Kelas"})
    fig.add_vline(x=1, line_dash="dash", line_color="#888")
    fig.add_hline(y=1, line_dash="dash", line_color="#888")
    fig.update_traces(textposition="top center", textfont_size=10)
    for x, y, t in [(0.02, 0.98, "PUZZLE"), (0.98, 0.98, "STAR"), (0.02, 0.02, "DOG"), (0.98, 0.02, "PLOWHORSE")]:
        fig.add_annotation(xref="paper", yref="paper", x=x, y=y, text=t, showarrow=False,
                           font=dict(color="#999", size=12), xanchor="left" if x < .5 else "right")
    st.plotly_chart(lib.style_fig(fig, 480), use_container_width=True)

    s = d.groupby("menu_class").agg(menu=("display_name", "count"), qty=("qty", "sum"), revenue=("revenue", "sum"))
    s["porsi_pendapatan"] = s.revenue / s.revenue.sum() * 100
    cols = st.columns(4)
    for c, k in zip(cols, ["Star", "Plowhorse", "Puzzle", "Dog"]):
        n = int(s.loc[k, "menu"]) if k in s.index else 0
        share = s.loc[k, "porsi_pendapatan"] if k in s.index else 0
        c.metric(k, f"{n} menu", f"{share:.1f}% pendapatan kategori", delta_color="off")
        c.caption(ACTIONS[k])

    st.subheader("Rincian menu")
    t = d.sort_values(["menu_class", "qty"], ascending=[True, False])[
        ["display_name", "menu_class", "qty", "menu_mix", "avg_unit_price", "revenue", "is_signature"]].copy()
    t["menu_mix"] *= 100
    t["Tindakan"] = t.menu_class.map(ACTIONS)
    st.dataframe(lib.styled(t.rename(columns={"display_name": "Menu", "menu_class": "Kelas", "qty": "Qty terjual",
                                   "menu_mix": "Menu mix", "avg_unit_price": "Harga rata-rata", "revenue": "Pendapatan",
                                   "is_signature": "Signature"}),
                            ints=["Qty terjual"], pct={"Menu mix": 1}, money=["Harga rata-rata", "Pendapatan"]),
                 hide_index=True, use_container_width=True)
