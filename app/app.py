"""PEA Tracker — suivi de PEA : positions, frais, gains réalisés et latents, signaux, historique."""
from __future__ import annotations

import os
import time

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import analyse
import auth
import backtest
import comparaison
import fiscalite
import repartition
import data
import frais
import importation
import journal
import maj
import rapport
import signals

st.set_page_config(page_title="PEA Tracker", page_icon="📈", layout="wide")
# En-tête plus compact : moins de marge au-dessus du contenu et autour du titre
st.markdown("""<style>
[data-testid="stMainBlockContainer"], .block-container { padding-top: 1.5rem; }
h1 { padding-top: 0.25rem; padding-bottom: 0.25rem; }
/* la barre d'en-tête Streamlit ne masque plus le haut de la page (son menu reste cliquable) */
[data-testid="stHeader"] { background: transparent; pointer-events: none; }
[data-testid="stHeader"] * { pointer-events: auto; }
</style>""", unsafe_allow_html=True)
auth.exiger(st)          # rien ne s'affiche tant que l'utilisateur n'est pas authentifié
# Titre et connexion sur la même ligne, pour un en-tête compact
c_titre, c_info, c_bouton = st.columns([6, 3, 1.5], vertical_alignment="center")
c_titre.title("📈 Mon PEA")
auth.bouton_deconnexion(st, c_info, c_bouton)

COULEURS = {"VENDRE": "#d62728", "ALLÉGER": "#ff7f0e", "CONSERVER": "#7f7f7f", "RENFORCER": "#2ca02c"}
VERT, ROUGE = "#2ca02c", "#d62728"


@st.cache_data(ttl=900, show_spinner=False)
def histo(ticker: str, periode: str, debut=None) -> pd.DataFrame:
    return signals.indicateurs(data.historique(ticker, periode, debut))


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def release():
    return maj.derniere_release()


def borne(x, mini, maxi):
    """Ramène x dans [mini, maxi] (évite StreamlitValueAboveMaxError / BelowMinError)."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return mini
    if x != x:  # NaN
        return mini
    return max(mini, min(maxi, x))


def eur(x: float, signe: bool = False) -> str:
    s = f"{x:+,.2f} €" if signe else f"{x:,.2f} €"
    return s.replace(",", " ").replace(".", ",")


def fmt_table(df: pd.DataFrame, euros=(), pcts=(), autres=None):
    f = {c: (lambda v: eur(v) if pd.notna(v) else "") for c in euros if c in df}
    f |= {c: (lambda v: f"{v:+.2f} %".replace(".", ",") if pd.notna(v) else "") for c in pcts if c in df}
    f |= autres or {}
    return df.style.format(f)


def couleur_signe(v):
    if isinstance(v, (int, float)) and pd.notna(v):
        return f"color:{VERT}" if v > 0 else f"color:{ROUGE}" if v < 0 else ""
    return ""


cfg = data.charger_config()
ops = data.charger_operations()
an = analyse.analyser(ops, cfg, histo)
res, rs = an.positions, an.resume

# ------------------------------------------------------------------ bandeau de mise à jour
version = maj.version_locale()
rel = release()
if rel and maj.mise_a_jour_disponible(version, rel["version"]):
    with st.container(border=True):
        c = st.columns([4, 1])
        c[0].markdown(f"🆕 **Version {rel['version']} disponible** (tu as la {version})")
        if rel["notes"]:
            with c[0].expander("Nouveautés"):
                st.markdown(rel["notes"])
        if maj.watchtower_configure():
            if c[1].button("Mettre à jour", type="primary", key="maj_bandeau", width="stretch"):
                try:
                    maj.lancer_watchtower(timeout=10)
                except Exception:
                    pass
                st.session_state["maj_lancee"] = time.time()
                st.rerun()
        else:
            c[1].caption("Installation : voir Réglages → Mise à jour")
if st.session_state.get("maj_lancee") and time.time() - st.session_state["maj_lancee"] < 180:
    st.info("⏳ Mise à jour en cours : téléchargement de la nouvelle version puis redémarrage. "
            "Recharge la page dans une à deux minutes.")

t_bord, t_detail, t_histo, t_analyse, t_pea, t_ops, t_regl = st.tabs(
    ["Tableau de bord", "Détail d'une ligne", "Historique & gains", "Analyse", "PEA & répartition",
     "Opérations", "Réglages"])

# ================================================================== Tableau de bord
with t_bord:
    if ops.empty:
        st.info("Commence par saisir tes achats dans l'onglet **Opérations** "
                "ou importe ton export d'historique Fortuneo. Les versements et dividendes sont facultatifs.")
    for e in an.erreurs:
        st.warning(e)
    if not res.empty:
        c = st.columns(4)
        c[0].metric("Valorisation des titres", eur(rs["valeur_titres"]),
                    f"{eur(rs.get('jour_eur', 0), True)} aujourd'hui")
        c[1].metric("Plus-value latente nette", eur(rs["latent_net"], True),
                    f"{rs['latent_net'] / rs['cout_detenu'] * 100:+.2f} %" if rs["cout_detenu"] else None,
                    help="Valeur actuelle − frais de vente estimés − coût d'achat (frais d'achat inclus).")
        c[2].metric("Gain total net depuis le début", eur(rs["gain_total_net"], True),
                    help="Plus-values réalisées nettes + dividendes − autres frais + latent net.")
        c[3].metric("Frais payés", eur(rs["frais_payes"]),
                    f"+ {eur(rs['frais_vente_estimes'])} si tu vendais tout", delta_color="off")
        if rs["a_des_versements"]:
            c = st.columns(4)
            c[0].metric("Capital versé (net)", eur(rs["capital_apporte"]))
            c[1].metric("Espèces théoriques", eur(rs["especes"]))
            total = rs["valeur_titres"] + rs["especes"]
            c[2].metric("Valeur totale du PEA", eur(total),
                        f"{(total / rs['capital_apporte'] - 1) * 100:+.2f} % vs versé" if rs["capital_apporte"] else None)

        st.subheader("Signaux")
        for _, r in res.sort_values("Score").iterrows():
            with st.expander(f"**{r['Signal']}** · {r['Ligne']} · {r['Perf nette %']:+.1f} % net"):
                st.markdown(
                    f"<span style='color:{COULEURS[r['Signal']]};font-weight:700'>{r['Signal']}</span> "
                    f"(score {r['Score']:+d}) — cours {eur(r['Cours'])}, PRU {eur(r['PRU'])} frais inclus, "
                    f"seuil de rentabilité après frais de vente {eur(r['Seuil de rentabilité'])}",
                    unsafe_allow_html=True)
                for raison in r["_raisons"]:
                    st.write("• " + raison)

        st.subheader("Positions")
        cols = ["Ligne", "Qté", "PRU", "Cours", "Jour %", "Moy. 1 sem.", "Moy. 1 mois", "Moy. 3 mois",
                "Valeur", "+/- value nette", "Perf nette %", "Seuil de rentabilité", "Tendance", "Signal"]
        st.dataframe(
            fmt_table(res[cols], euros=["PRU", "Cours", "Moy. 1 sem.", "Moy. 1 mois", "Moy. 3 mois", "Valeur",
                                        "+/- value nette", "Seuil de rentabilité"],
                      pcts=["Jour %", "Perf nette %"], autres={"Qté": "{:g}"})
            .map(couleur_signe, subset=["Jour %", "+/- value nette", "Perf nette %"])
            .map(lambda v: f"color:{COULEURS.get(v, '')}", subset=["Signal"]),
            hide_index=True, width="stretch")
        fig = go.Figure(go.Pie(labels=res["Ligne"], values=res["Valeur"], hole=0.55))
        fig.update_layout(title="Répartition", height=340, margin=dict(t=40, b=0, l=0, r=0))
        st.plotly_chart(fig, width="stretch")
    st.caption("Signaux issus de règles techniques simples. Ce n'est pas un conseil en investissement. "
               "Cours Yahoo Finance, en différé.")

# ================================================================== Détail
with t_detail:
    if res.empty:
        st.info("Aucune ligne détenue.")
    else:
        choix = st.selectbox("Ligne", res["Ticker"], format_func=lambda t: res.set_index("Ticker").loc[t, "Ligne"])
        h = an.historiques[choix]
        r = res.set_index("Ticker").loc[choix]
        c = st.columns(len(signals.MOYENNES_AFFICHEES) + 1)
        c[0].metric("Cours", eur(r["Cours"]), f"{r['Perf nette %']:+.1f} % net")
        for col, k in zip(c[1:], signals.MOYENNES_AFFICHEES):
            m = r[f"Moy. {k}"]
            if pd.isna(m):
                col.metric(f"Moyenne {k}", "n/d", help="Historique trop court pour cette période.")
            else:
                col.metric(f"Moyenne {k}", eur(m), f"cours {(r['Cours'] / m - 1) * 100:+.1f} %")
        c = st.columns(4)
        c[0].metric("PRU frais inclus", eur(r["PRU"]), f"{eur(r['PRU hors frais'])} hors frais", delta_color="off")
        c[1].metric("Frais d'achat dans le PRU", eur(r["Frais d'achat"]))
        c[2].metric("Frais de vente estimés", eur(r["Frais de vente estimés"]))
        c[3].metric("Seuil de rentabilité", eur(r["Seuil de rentabilité"]),
                    help="Cours de vente à partir duquel tu ne perds rien, frais d'achat et de vente compris.")

        vue = h[h.index >= (r["_debut"] - pd.Timedelta(days=90) if pd.notna(r["_debut"]) else h.index[0])]
        # graphique dédié : cours et moyennes
        fm = go.Figure()
        fm.add_trace(go.Scatter(x=vue.index, y=vue["Close"], name="Cours", line=dict(width=2)))
        fm.add_trace(go.Scatter(x=vue.index, y=vue["SMA50"], name="Moy. 50 j", line=dict(dash="dot")))
        fm.add_trace(go.Scatter(x=vue.index, y=vue["SMA200"], name="Moy. 200 j", line=dict(dash="dash")))
        for k, jours in signals.MOYENNES_AFFICHEES.items():
            if pd.isna(r[f"Moy. {k}"]):
                continue
            fm.add_trace(go.Scatter(x=[max(h.index[-1] - pd.Timedelta(days=jours), vue.index[0]), h.index[-1]],
                                    y=[r[f"Moy. {k}"]] * 2, mode="lines", name=f"Moy. {k}", line=dict(width=3)))
        fm.update_layout(height=380, margin=dict(t=30, b=0, l=0, r=0), legend=dict(orientation="h"),
                         title=dict(text="Cours et moyennes", font=dict(size=14)))
        st.plotly_chart(fm, width="stretch")

        # autres données : Bollinger, PRU, stop-loss, objectif, opérations (sans cours ni moyennes)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=vue.index, y=vue["BB_haut"], line=dict(width=0), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=vue.index, y=vue["BB_bas"], fill="tonexty", line=dict(width=0),
                                 fillcolor="rgba(150,150,150,0.15)", name="Bollinger"))
        fig.add_hline(y=r["PRU"], line_color="black", annotation_text=f"PRU {r['PRU']:.2f}")
        fig.add_hline(y=r["PRU"] * (1 - cfg["stop_loss_pct"] / 100), line_color=ROUGE, line_dash="dot",
                      annotation_text="Stop-loss")
        fig.add_hline(y=r["PRU"] * (1 + cfg["take_profit_pct"] / 100), line_color=VERT, line_dash="dot",
                      annotation_text="Objectif")
        # opérations sur la ligne
        o = journal.normaliser(ops)
        o = o[(o["ticker"] == choix) & o["type"].isin(["ACHAT", "VENTE"])]
        for typ, sym, coul in (("ACHAT", "triangle-up", VERT), ("VENTE", "triangle-down", ROUGE)):
            s = o[o["type"] == typ]
            if not s.empty:
                fig.add_trace(go.Scatter(x=s["date"], y=s["prix"], mode="markers", name=typ.capitalize() + "s",
                                         marker=dict(symbol=sym, size=12, color=coul),
                                         text=[f"{q:g} × {p:.2f} € · frais {c + t:.2f} €" for q, p, c, t in
                                               zip(s["quantite"], s["prix"], s["courtage"], s["ttf"])],
                                         hovertemplate="%{x|%d/%m/%Y} %{text}<extra></extra>"))
        fig.update_layout(height=420, margin=dict(t=30, b=0, l=0, r=0), legend=dict(orientation="h"),
                          title=dict(text="Bollinger, PRU, seuils et opérations", font=dict(size=14)))
        st.plotly_chart(fig, width="stretch")
        fr = go.Figure(go.Scatter(x=vue.index, y=vue["RSI14"], name="RSI 14"))
        fr.add_hrect(y0=cfg["rsi_bas"], y1=cfg["rsi_haut"], fillcolor="rgba(150,150,150,0.1)", line_width=0)
        fr.update_layout(height=170, margin=dict(t=10, b=0, l=0, r=0), yaxis=dict(range=[0, 100], title="RSI"))
        st.plotly_chart(fr, width="stretch")

        st.markdown("**Simuler un ordre sur cette ligne**")
        c = st.columns([1, 1, 1, 2])
        sens = c[0].radio("Sens", ["ACHAT", "VENTE"], horizontal=True, key="sim_sens")
        q_sim = c[1].number_input("Quantité", 1, 100000, int(borne(cfg["montant_renfort"] // r["Cours"], 1, 100000)), key="sim_q")
        p_sim = c[2].number_input("Cours", 0.01, value=float(round(r["Cours"], 2)), key="sim_p")
        e = frais.estimer(sens, q_sim, p_sim, choix, cfg, pd.Timestamp.today(), ops)
        if sens == "ACHAT":
            nouveau = (r["Coût total"] + e["montant"] + e["total"]) / (r["Qté"] + q_sim)
            c[3].write(f"Montant {eur(e['montant'])} · courtage {eur(e['courtage'])} · TTF {eur(e['ttf'])}  \n"
                       f"**PRU : {eur(r['PRU'])} → {eur(nouveau)}**")
        else:
            q_v = min(q_sim, r["Qté"])
            pv = q_v * p_sim - e["courtage"] - r["PRU"] * q_v
            c[3].write(f"Montant {eur(q_v * p_sim)} · courtage {eur(e['courtage'])}  \n"
                       f"**Plus-value nette : {eur(pv, True)}**")

# ================================================================== Historique & gains
with t_histo:
    s = an.serie
    if s.empty:
        st.info("Pas encore d'historique : saisis tes opérations.")
    else:
        c = st.columns(4)
        c[0].metric("Gain total net", eur(rs["gain_total_net"], True))
        c[1].metric("Plus-values réalisées nettes", eur(rs["realise_net"], True))
        c[2].metric("Latent net (si tout vendu)", eur(rs["latent_net"], True))
        c[3].metric("Dividendes", eur(rs["dividendes"]))

        fig = go.Figure()
        fig.add_trace(go.Scatter(x=s.index, y=s["Coût des titres détenus"], name="Coût des titres détenus (frais inclus)",
                                 line=dict(color="#888", dash="dash")))
        fig.add_trace(go.Scatter(x=s.index, y=s["Valeur des titres"], name="Valeur des titres", line=dict(width=2)))
        fig.update_layout(title="Valeur du portefeuille vs ce qu'il t'a coûté", height=360,
                          margin=dict(t=40, b=0, l=0, r=0), legend=dict(orientation="h"))
        st.plotly_chart(fig, width="stretch")

        fig = go.Figure()
        g = s["Gain cumulé"]
        fig.add_trace(go.Scatter(x=s.index, y=g.clip(lower=0), fill="tozeroy", line=dict(width=0),
                                 fillcolor="rgba(44,160,44,0.25)", showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=s.index, y=g.clip(upper=0), fill="tozeroy", line=dict(width=0),
                                 fillcolor="rgba(214,39,40,0.25)", showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=s.index, y=g, name="Gain cumulé (réalisé + latent + dividendes)",
                                 line=dict(color="#222", width=2)))
        fig.add_trace(go.Scatter(x=s.index, y=s["Plus-values réalisées nettes"], name="Dont réalisé net",
                                 line=dict(color="#1f77b4", dash="dot")))
        fig.add_trace(go.Scatter(x=s.index, y=-s["Frais payés"], name="Frais payés (cumul)",
                                 line=dict(color=ROUGE, dash="dot")))
        fig.update_layout(title="Argent gagné ou perdu au fil du temps", height=380,
                          margin=dict(t=40, b=0, l=0, r=0), legend=dict(orientation="h"))
        st.plotly_chart(fig, width="stretch")
        st.caption("Le latent est compté ici avant frais de vente ; les chiffres « nets » plus haut les déduisent.")

        pa = an.par_annee
        st.subheader("Par année")
        if "Gain de l'année (réalisé + latent)" in pa:
            fig = go.Figure(go.Bar(x=pa.index.astype(str), y=pa["Gain de l'année (réalisé + latent)"],
                                   marker_color=[VERT if v >= 0 else ROUGE for v in pa["Gain de l'année (réalisé + latent)"]]))
            fig.update_layout(height=260, margin=dict(t=10, b=0, l=0, r=0), yaxis_title="€")
            st.plotly_chart(fig, width="stretch")
        st.dataframe(fmt_table(pa.reset_index(), euros=list(pa.columns), autres={"Année": "{}"})
                     .map(couleur_signe, subset=[c for c in pa.columns if "Gain" in c or "Plus-values" in c]),
                     hide_index=True, width="stretch")

        st.subheader("Par ligne (y compris lignes soldées)")
        pl = an.par_ligne
        if not pl.empty:
            st.dataframe(fmt_table(pl, euros=[c for c in pl.columns if c not in ("Ligne", "Ticker", "Statut")])
                         .map(couleur_signe, subset=["Plus-value réalisée nette", "Latente nette", "Gain total net"]),
                         hide_index=True, width="stretch")

        st.subheader("Ventes réalisées")
        v = an.journal.ventes_df()
        if v.empty:
            st.write("Aucune vente pour l'instant.")
        else:
            v = v.sort_values("Date", ascending=False)
            st.dataframe(fmt_table(v, euros=["Prix de vente", "PRU (frais inclus)", "Produit brut",
                                             "Coût d'achat (hors frais)", "Frais d'achat imputés", "Frais de vente",
                                             "Plus-value brute", "Plus-value nette"],
                                   pcts=["Perf. nette %"],
                                   autres={"Date": lambda d: f"{d:%d/%m/%Y}", "Quantité": "{:g}",
                                           "Durée de détention (j)": lambda x: "" if pd.isna(x) else f"{x:.0f}"})
                         .map(couleur_signe, subset=["Plus-value brute", "Plus-value nette", "Perf. nette %"]),
                         hide_index=True, width="stretch")

        st.subheader("Frais")
        c = st.columns(4)
        c[0].metric("Courtage à l'achat", eur(rs["courtage_achat"]))
        c[1].metric("Courtage à la vente", eur(rs["courtage_vente"]))
        c[2].metric("Taxe sur les transactions (TTF)", eur(rs["ttf"]))
        c[3].metric("Autres frais", eur(rs["autres_frais"]))
        gains_bruts = rs["gain_total_net"] + rs["frais_payes"] + rs["frais_vente_estimes"]
        if gains_bruts > 0:
            st.write(f"Les frais (payés + vente estimée) représentent "
                     f"**{(rs['frais_payes'] + rs['frais_vente_estimes']) / gains_bruts * 100:.1f} %** "
                     f"de tes gains avant frais.")

# ================================================================== Analyse
def pct_tri(x):
    return "—" if x is None or pd.isna(x) else f"{x * 100:+.1f} %/an".replace(".", ",")


@st.cache_data(ttl=3600, show_spinner=False)
def bt_tester(lignes, _historiques, cle_histo, cfg_bt):
    return backtest.tester(lignes, _historiques, cfg_bt)


with t_analyse:
    if an.journal.etats == [] or an.serie.empty:
        st.info("Importe ou saisis tes opérations pour lancer l'analyse.")
    else:
        # ---------------------------------------------------- 1. face à un ETF
        st.subheader("Face à un ETF Monde")
        st.caption("Chaque euro investi dans un achat (frais compris) est placé le même jour dans l'ETF de "
                   "référence ; chaque euro récupéré par une vente en est retiré le même jour. Même argent, mêmes "
                   "dates : seul le choix des titres diffère.")
        refs = dict(comparaison.REFERENCES)
        if cfg["reference"] not in refs:
            refs[cfg["reference"]] = cfg["reference"]
        ref = st.selectbox("ETF de référence", list(refs), index=list(refs).index(cfg["reference"]),
                           format_func=lambda t: f"{refs[t]} ({t})")
        if ref != cfg["reference"]:
            data.sauver_config(cfg | {"reference": ref})
            cfg["reference"] = ref
        debut_ops = an.journal.etats[0]["date"]
        try:
            h_ref = histo(ref, cfg["historique"], debut_ops)
            cmp_ = comparaison.comparer(an, h_ref["Close"], ref, cfg)
        except Exception as e:
            cmp_ = None
            st.warning(f"Cours de {ref} indisponibles : {e}")
        if cmp_:
            for a in cmp_.alertes:
                st.caption("⚠️ " + a)
            ecart = cmp_.gain_toi - cmp_.gain_ref
            c = st.columns(3)
            c[0].metric("Ton gain net", eur(cmp_.gain_toi, True), pct_tri(cmp_.tri_toi), delta_color="off")
            c[1].metric(f"Même argent dans {ref}", eur(cmp_.gain_ref, True), pct_tri(cmp_.tri_ref), delta_color="off")
            c[2].metric("Écart", eur(ecart, True),
                        "tes choix font mieux" if ecart > 0 else "l'ETF fait mieux",
                        delta_color="normal" if ecart > 0 else "inverse")
            st.caption(f"Sur {cmp_.duree_jours} jours, {eur(cmp_.investi)} investis au total. "
                       "Le taux annualisé (TRI) tient compte des dates de chaque achat et vente.")
            fig = go.Figure()
            for nom, coul in zip(cmp_.serie.columns, ["#222", "#1f77b4"]):
                fig.add_trace(go.Scatter(x=cmp_.serie.index, y=cmp_.serie[nom], name=nom, line=dict(color=coul, width=2)))
            fig.update_layout(title="Gain cumulé (avant frais de vente)", height=340, margin=dict(t=40, b=0, l=0, r=0),
                              legend=dict(orientation="h"), yaxis_title="€")
            st.plotly_chart(fig, width="stretch")
            if not cmp_.par_ligne.empty:
                st.markdown("**Ligne par ligne** : chaque ligne face au même argent placé dans l'ETF aux mêmes dates")
                st.dataframe(fmt_table(cmp_.par_ligne.drop(columns="Ticker"),
                                       euros=["Investi", "Gain de la ligne", "Même argent dans la référence", "Écart"])
                             .map(couleur_signe, subset=["Gain de la ligne", "Même argent dans la référence", "Écart"]),
                             hide_index=True, width="stretch")

        # ---------------------------------------------------- 2. test des signaux
        st.subheader("Tester les signaux sur le passé")
        st.caption("Si tu avais suivi les signaux à la lettre (vendre, alléger de moitié, renforcer du montant "
                   "de l'achat initial, racheter quand la tendance redevient haussière), aurais-tu fait "
                   "mieux qu'en conservant ? Chaque jour, seules les données connues ce jour-là sont utilisées. "
                   "Frais déduits à chaque ordre.")
        mode = st.radio("Période", ["Depuis mes achats", "Sur plusieurs années"], horizontal=True)
        tickers_bt = sorted(an.journal.positions)
        if mode == "Depuis mes achats":
            mv = comparaison._mouvements(an.journal)
            premiers = mv[mv["investi"] > 0].sort_values("date").groupby("ticker").first()
            lignes_bt = [(t, r["date"], float(r["investi"])) for t, r in premiers.iterrows() if t in an.historiques]
            hist_bt = an.historiques
        else:
            n = st.slider("Années", 1, 5, int(borne(cfg["backtest_annees"], 1, 5)))
            debut_bt = pd.Timestamp.today().normalize() - pd.DateOffset(years=n)
            hist_bt = {}
            for t in tickers_bt:
                try:
                    hist_bt[t] = histo(t, "5y", debut_bt)
                except Exception as e:
                    st.caption(f"{t} : cours indisponibles ({e})")
            lignes_bt = [(t, debut_bt, 1000.0) for t in hist_bt]
            st.caption("Chaque ligne démarre avec 1 000 € à la même date.")
        cle_h = tuple((t, len(h), float(h["Close"].iloc[-1])) for t, h in sorted(hist_bt.items()))
        cfg_bt = {k: cfg[k] for k in data.CONFIG_DEFAUT if k not in ("reference",)}
        with st.spinner("Simulation jour par jour…"):
            r_bt = bt_tester(tuple(lignes_bt), hist_bt, cle_h, cfg_bt)
        if r_bt.empty:
            st.info("Pas assez d'historique pour tester.")
        else:
            tot_c, tot_s = r_bt["Conserver : gain"].sum(), r_bt["Signaux : gain"].sum()
            c = st.columns(3)
            c[0].metric("En conservant", eur(tot_c, True))
            c[1].metric("En suivant les signaux", eur(tot_s, True),
                        f"{int(r_bt['Signaux : ordres'].sum())} ordres, {eur(r_bt['Signaux : frais'].sum())} de frais",
                        delta_color="off")
            c[2].metric("Écart", eur(tot_s - tot_c, True),
                        "les signaux font mieux" if tot_s > tot_c else "conserver fait mieux",
                        delta_color="normal" if tot_s > tot_c else "inverse")
            noms = {t: (an.journal.positions[t].nom or t) for t in r_bt["Ticker"]}
            vue = r_bt.drop(columns="_journal").assign(Ligne=r_bt["Ticker"].map(noms))
            vue = vue[["Ligne", "Début", "Jours", "Conserver : gain", "Conserver : TRI", "Signaux : gain",
                       "Signaux : TRI", "Signaux : ordres", "Signaux : frais", "Écart"]]
            st.dataframe(fmt_table(vue, euros=["Conserver : gain", "Signaux : gain", "Signaux : frais", "Écart"],
                                   autres={"Début": lambda d: f"{d:%d/%m/%Y}",
                                           "Conserver : TRI": pct_tri, "Signaux : TRI": pct_tri})
                         .map(couleur_signe, subset=["Conserver : gain", "Signaux : gain", "Écart"]),
                         hide_index=True, width="stretch")
            if (r_bt["Jours"] < 365).any():
                st.caption("⚠️ Certaines lignes ont moins d'un an d'historique : le test « Sur plusieurs années » "
                           "est plus parlant.")
            with st.expander("Ordres simulés, ligne par ligne"):
                for _, r in r_bt.iterrows():
                    st.markdown(f"**{noms[r['Ticker']]}**")
                    j = pd.DataFrame(r["_journal"])
                    st.dataframe(fmt_table(j, euros=["Cours", "Frais"],
                                           autres={"Date": lambda d: f"{d:%d/%m/%Y}", "Quantité": "{:g}"}),
                                 hide_index=True, width="stretch")

            st.markdown("**Et avec d'autres réglages de stop ?**")
            cle_var = ("variantes", tuple(lignes_bt), cle_h, tuple(sorted(cfg_bt.items(), key=str)))
            if st.button("Essayer 16 combinaisons de stop-loss et de stop suiveur"):
                barre = st.progress(0.0, text="Simulation…")
                st.session_state[cle_var] = backtest.variantes(
                    lignes_bt, hist_bt, cfg_bt, lambda f: barre.progress(f, text=f"Simulation… {f:.0%}"))
                barre.empty()
            var = st.session_state.get(cle_var)
            if var is not None and not var.empty:
                st.dataframe(fmt_table(var.drop(columns="_actuel"),
                                       euros=["Gain des signaux", "Gain en conservant", "Frais", "Écart"])
                             .apply(lambda r: ["font-weight:700;background:rgba(31,119,180,0.08)"
                                               if var.loc[r.name, "_actuel"] else "" for _ in r], axis=1)
                             .map(couleur_signe, subset=["Gain des signaux", "Écart"]),
                             hide_index=True, width="stretch")
                st.caption("En gras : tes réglages actuels. Attention : le meilleur réglage sur le passé n'est pas "
                           "forcément le meilleur à venir (surtout sur une période courte). Pour en changer : "
                           "onglet Réglages → Signaux.")

# ---------------------------------------------------- 3. avant de passer un ordre
with t_analyse:
    st.subheader("Avant de passer un ordre")
    st.caption(f"Coût estimé selon ta formule **{cfg['formule']}** (modifiable dans Réglages → Frais), "
               "avec des pistes pour payer moins.")
    connus_o = {t: (p.nom or t) for t, p in an.journal.positions.items()}
    c = st.columns([1, 2, 1, 1])
    sens_o = c[0].radio("Sens", ["ACHAT", "VENTE"], key="po_sens")
    choix_o = c[1].selectbox("Valeur", list(connus_o) + ["Autre valeur"], key="po_tk",
                             format_func=lambda t: f"{connus_o[t]} ({t})" if t in connus_o else t)
    tk_o = c[1].text_input("Ticker", key="po_autre").strip().upper() if choix_o == "Autre valeur" else choix_o
    montant_o = c[2].number_input("Montant (€)", 10.0, 1_000_000.0, 500.0, 50.0, key="po_m")
    date_o = c[3].date_input("Date prévue", format="DD/MM/YYYY", key="po_d")
    ttf_defaut = tk_o in cfg.get("ttf_tickers", []) or (
        importation.ticker_connu(connus_o.get(tk_o, tk_o)) == tk_o and tk_o not in comparaison.REFERENCES
        and tk_o not in ("WPEA.PA", "DCAM.PA", "PAEEM.PA", "PUST.PA", "PSP5.PA", "ESE.PA", "CW8.PA"))
    soumis = st.checkbox("Action française de plus d'1 Md€ (soumise à la TTF)", value=bool(ttf_defaut),
                         disabled=sens_o == "VENTE", key=f"po_ttf_{tk_o}")
    montant_exec = montant_o
    if tk_o in an.historiques:
        cours_o = float(an.historiques[tk_o]["Close"].iloc[-1])
        q_o = int(montant_o // cours_o)
        if q_o >= 1:
            montant_exec = q_o * cours_o
            st.caption(f"Au dernier cours ({eur(cours_o)}) : {q_o} titre(s), soit {eur(montant_exec)}. "
                       "Les frais sont calculés sur ce montant.")
    po = frais.preparer_ordre(sens_o, montant_exec, tk_o, soumis, cfg, pd.Timestamp(date_o), ops)
    c = st.columns(4)
    c[0].metric("Courtage", eur(po["courtage"]))
    c[1].metric("TTF", eur(po["ttf"]))
    c[2].metric("Total des frais", eur(po["total"]), f"{po['pct']:.2f} % de l'ordre".replace(".", ","), delta_color="off")
    if sens_o == "ACHAT":
        c[3].metric("Hausse nécessaire", f"{po['hausse_necessaire']:.2f} %".replace(".", ","),
                    help="Hausse du cours pour couvrir les frais d'achat et la revente future du même montant.")
    for conseil in po["conseils"]:
        st.write(conseil)

    st.subheader("Ta formule de courtage est-elle la bonne ?")
    cf = frais.comparer_formules(ops)
    if cf.empty:
        st.write("Pas encore d'ordre enregistré.")
    else:
        meilleure = cf.iloc[0]
        actuelle = cf[cf["Formule"] == cfg["formule"]]
        st.dataframe(cf.rename(columns={"Courtage": "Courtage estimé"})
                     .style.format({"Courtage estimé": eur, "Payé réellement": eur})
                     .apply(lambda r: ["font-weight:700" if r["Formule"] == cfg["formule"] else "" for _ in r], axis=1),
                     hide_index=True, width="stretch")
        if not actuelle.empty and meilleure["Formule"] != cfg["formule"]:
            st.info(f"Sur tes {int(meilleure['Ordres'])} ordres, **{meilleure['Formule']}** aurait coûté "
                    f"{eur(float(actuelle['Courtage'].iloc[0]) - float(meilleure['Courtage']))} de moins que "
                    f"{cfg['formule']}. Vérifie aussi l'abonnement éventuel de la formule sur fortuneo.fr.")
        else:
            st.success(f"**{cfg['formule']}** est la formule la moins chère pour ta façon d'investir.")
        st.caption("Courtage recalculé ordre par ordre avec chaque grille (ordres offerts promotionnels non "
                   "comptés). La TTF est la même quelle que soit la formule.")

# ================================================================== PEA & répartition
@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def meta_yahoo(tickers_noms: tuple) -> dict:
    cache = repartition.charger_cache()
    complet = repartition.completer(dict(tickers_noms), cache, repartition.info_yahoo)
    if complet != cache:
        repartition.sauver_cache(complet)
    return complet


with t_pea:
    if an.journal.etats == []:
        st.info("Importe ou saisis tes opérations pour voir le suivi de ton PEA.")
    else:
        st.subheader("Ton plan")
        ouv_cfg = cfg.get("date_ouverture")
        ep = fiscalite.etat(an, ouv_cfg)
        c = st.columns(4)
        c[0].metric("Ouverture", f"{ep.ouverture:%d/%m/%Y}",
                    "date de la 1re opération : à corriger dans Réglages" if not ouv_cfg else None, delta_color="off")
        if ep.jours_restants:
            auj = pd.Timestamp.today().normalize()
            n_mois = (ep.cinq_ans.year - auj.year) * 12 + ep.cinq_ans.month - auj.month - (ep.cinq_ans.day < auj.day)
            ans, mois = divmod(max(0, n_mois), 12)
            c[1].metric("Cap des 5 ans", f"{ep.cinq_ans:%d/%m/%Y}", f"dans {ans} an(s) {mois} mois", delta_color="off")
        else:
            c[1].metric("Cap des 5 ans", "✅ atteint", f"depuis le {ep.cinq_ans:%d/%m/%Y}", delta_color="off")
        c[2].metric("Versements" + (" (estimés)" if ep.versements_estimes else ""), eur(ep.versements),
                    f"{ep.versements / fiscalite.PLAFOND * 100:.1f} % du plafond de 150 000 €".replace(".", ","),
                    delta_color="off")
        c[3].metric("Gain latent du plan", eur(ep.gain, True), f"valeur {eur(ep.valeur)}", delta_color="off")
        st.progress(min(1.0, max(0.0, ep.versements / fiscalite.PLAFOND)),
                    text=f"Encore {eur(max(0, fiscalite.PLAFOND - ep.versements))} de versements possibles")
        if ep.versements_estimes:
            st.caption("Versements estimés à partir de tes achats, ventes et dividendes (argent supposé "
                       "entièrement réinvesti). Pour un chiffre exact, ajoute une opération VERSEMENT avec le total "
                       "versé affiché par Fortuneo.")

        st.subheader("Et si je retirais ?")
        c = st.columns(2)
        max_ret = max(1.0, float(ep.valeur))
        m_ret = c[0].number_input("Montant du retrait (€)", 0.0, max_ret,
                                  borne(round(max(ep.valeur, 0), 0), 0.0, max_ret), 100.0, key="ret_m")
        d_ret = c[1].date_input("Date", format="DD/MM/YYYY", key="ret_d")
        r_ret = fiscalite.retrait(ep, m_ret, pd.Timestamp(d_ret))
        c = st.columns(4)
        c[0].metric("Part de gain", eur(r_ret["part_gain"]))
        c[1].metric("Prélèvements sociaux (18,6 %)", eur(r_ret["prelevements_sociaux"]))
        c[2].metric("Impôt sur le revenu (12,8 %)", eur(r_ret["impot_revenu"]))
        c[3].metric("Tu toucherais", eur(r_ret["net"]), f"{r_ret['taux_effectif']:.1f} % prélevés".replace(".", ","),
                    delta_color="off")
        if r_ret["cloture"]:
            jours = (ep.cinq_ans - pd.Timestamp(d_ret)).days
            st.warning(f"Avant les 5 ans, tout retrait **clôture le PEA** et le gain est imposé à 31,4 %. "
                       f"En attendant le {ep.cinq_ans:%d/%m/%Y} ({jours} jours), tu économiserais "
                       f"{eur(r_ret['impot_revenu'])} d'impôt et garderais ton plan ouvert.")
        else:
            st.success("Après 5 ans : pas d'impôt sur le revenu, seulement les prélèvements sociaux. "
                       "Le plan reste ouvert et tu peux continuer à verser.")
        st.caption("Estimation hors cas particuliers (PEA ouvert avant 2018, rente viagère, option pour le barème). "
                   "Ce n'est pas un conseil fiscal.")

        st.subheader("Répartition")
        if res.empty:
            st.write("Aucune ligne détenue.")
        else:
            noms_r = tuple(sorted((t, an.journal.positions[t].nom or t) for t in res["Ticker"]))
            with st.spinner("Secteurs et pays…"):
                meta = meta_yahoo(noms_r)
            tab_r = repartition.tableau(res, meta, cfg.get("repartition", {}))
            c = st.columns(3)
            for col, axe in zip(c, ["Type", "Secteur", "Zone"]):
                g = tab_r.groupby(axe)["Valeur"].sum().sort_values(ascending=False)
                fig = go.Figure(go.Pie(labels=g.index, values=g.values, hole=0.5, textinfo="percent",
                                       sort=False))
                fig.update_layout(title=axe, height=300, margin=dict(t=40, b=0, l=0, r=0),
                                  legend=dict(orientation="h", y=-0.1))
                col.plotly_chart(fig, width="stretch")
            for constat in repartition.concentration(tab_r):
                st.write(constat)
            with st.expander("Corriger le type, le secteur ou la zone d'une ligne"):
                edit_r = st.data_editor(tab_r[["Ligne", "Ticker", "Type", "Secteur", "Zone"]], hide_index=True,
                                        disabled=["Ligne", "Ticker"], width="stretch", key="edit_rep",
                                        column_config={"Type": st.column_config.SelectboxColumn(options=["Action", "ETF"])})
                if st.button("Enregistrer les corrections"):
                    corr = {r["Ticker"]: {"type": r["Type"], "secteur": r["Secteur"], "zone": r["Zone"]}
                            for _, r in edit_r.iterrows()}
                    data.sauver_config(cfg | {"repartition": corr})
                    st.rerun()
            st.caption("Les ETF sont comptés comme un bloc (zone d'après leur nom) : leur contenu détaillé "
                       "n'est pas décomposé.")

# ================================================================== Opérations
with t_ops:
    st.markdown("Saisis chaque opération telle qu'elle figure sur ton **avis d'opéré** Fortuneo "
                "(courtage et TTF réels). Sans avis, les frais sont estimés selon ta formule "
                f"(**{cfg['formule']}**, modifiable dans Réglages).")
    with st.expander("🔎 Trouver un ticker Yahoo (ISIN ou nom)"):
        q = st.text_input("ISIN ou nom", placeholder="FR0000120271 ou TotalEnergies", key="recherche")
        if q:
            trouves = data.rechercher_ticker(q)
            st.dataframe(pd.DataFrame(trouves), hide_index=True) if trouves else st.warning("Rien trouvé.")

    st.subheader("Importer un historique")
    st.caption("Export des opérations de ton PEA (Fortuneo ou autre courtier), en CSV ou Excel. "
               "Tu peux réimporter un export plus récent : les opérations déjà présentes sont ignorées.")
    fichier_hist = st.file_uploader("Fichier d'export", type=["csv", "txt", "xlsx", "xls"], key="import_hist")
    if fichier_hist is not None:
        try:
            brut = importation.lire(fichier_hist.getvalue(), fichier_hist.name)
        except Exception as e:
            st.error(f"Lecture impossible : {e}")
            brut = None
        if brut is not None:
            with st.expander(f"Fichier lu : {len(brut)} lignes. Colonnes reconnues (modifiables)", expanded=False):
                devine = importation.deviner_colonnes(list(brut.columns))
                options = ["—"] + list(brut.columns)
                cols_imp = {}
                grille = st.columns(3)
                for k, (role, libelle) in enumerate(importation.ROLES.items()):
                    v = devine.get(role)
                    choix = grille[k % 3].selectbox(libelle, options, index=options.index(v) if v in options else 0,
                                                    key=f"imp_col_{role}_{fichier_hist.name}")
                    cols_imp[role] = None if choix == "—" else choix
                st.dataframe(brut.head(8), hide_index=True, width="stretch")

            correspondances = dict(cfg.get("isin_tickers", {}))
            prep = importation.preparer(brut, cols_imp, correspondances, ops)
            manquants = importation.valeurs_sans_ticker(prep)
            if not manquants.empty:
                st.markdown(f"**{len(manquants)} valeur(s) à associer à un ticker Yahoo**")
                cle_sugg = f"imp_sugg_{fichier_hist.name}"
                if st.button("🔎 Rechercher les tickers automatiquement"):
                    with st.spinner("Recherche…"):
                        st.session_state[cle_sugg] = importation.resoudre_isins(
                            [r["isin"] or r["nom"] for _, r in manquants.iterrows()], data.rechercher_ticker)
                sugg = st.session_state.get(cle_sugg, {})
                manquants["ticker"] = [sugg.get(r["isin"] or r["nom"], "") for _, r in manquants.iterrows()]
                saisis = st.data_editor(
                    manquants, hide_index=True, width="stretch", key=f"imp_tk_{fichier_hist.name}_{len(sugg)}",
                    disabled=["isin", "nom"],
                    column_config={"isin": "ISIN", "nom": "Valeur",
                                   "ticker": st.column_config.TextColumn("Ticker Yahoo (ex. TTE.PA)")})
                for _, r in saisis.iterrows():
                    if str(r["ticker"] or "").strip():
                        correspondances[r["isin"] or r["nom"]] = str(r["ticker"]).strip().upper()
                prep = importation.preparer(brut, cols_imp, correspondances, ops)

            compte = prep["statut"].value_counts()
            c = st.columns(4)
            c[0].metric("À importer", int(compte.get("OK", 0)))
            c[1].metric("Déjà présentes", int(compte.get("Doublon", 0)))
            c[2].metric("À compléter", int(compte.get("À compléter", 0)))
            c[3].metric("Ignorées", int(compte.get("Ignorée", 0)))
            st.dataframe(
                prep[["statut", "date", "type", "ticker", "nom", "quantite", "prix", "courtage", "ttf", "montant", "raison"]]
                .style.format({"date": lambda d: f"{d:%d/%m/%Y}" if pd.notna(d) else "", "quantite": "{:g}",
                               "prix": "{:.4f}", "courtage": "{:.2f}", "ttf": "{:.2f}", "montant": "{:.2f}"})
                .map(lambda v: {"OK": f"color:{VERT}", "À compléter": "color:#ff7f0e", "Doublon": "color:#888",
                                "Ignorée": "color:#888"}.get(v, ""), subset=["statut"]),
                hide_index=True, width="stretch", height=320)
            n_ok = int(compte.get("OK", 0))
            if st.button(f"⬆️ Importer {n_ok} opération(s)", type="primary", disabled=n_ok == 0):
                data.sauver_operations(pd.concat([ops, importation.a_importer(prep)], ignore_index=True))
                ttf = sorted(set(cfg.get("ttf_tickers", [])) | importation.tickers_avec_ttf(prep))
                data.sauver_config(cfg | {"isin_tickers": correspondances, "ttf_tickers": ttf})
                st.cache_data.clear()
                st.session_state.pop("import_hist", None)
                st.success(f"{n_ok} opérations importées.")
                st.rerun()

    with st.expander("📂 Import automatique depuis le NAS"):
        st.write("Dépose ton export Fortuneo dans le dossier **`/docker/pea-tracker/data/import`** du Synology "
                 "(File Station, ou Synology Drive). Il est importé dans les 5 minutes, sans doublons, puis rangé "
                 "dans `import/traites`. Les valeurs inconnues sont laissées de côté : importe alors le fichier "
                 "ici pour leur associer un ticker.")
        journal_imp = rapport._lire(rapport.JOURNAL_IMPORT, [])
        if journal_imp:
            st.dataframe(pd.DataFrame([{"Date": pd.to_datetime(r["date"], format="%Y%m%d-%H%M%S"),
                                        "Fichier": r["fichier"], "Résultat": importation.resume_import(r)}
                                       for r in journal_imp[:10]]),
                         hide_index=True, width="stretch",
                         column_config={"Date": st.column_config.DatetimeColumn(format="DD/MM/YYYY HH:mm")})
        else:
            st.caption("Aucun import automatique pour l'instant.")

    st.subheader("Ajouter une opération")
    connus = journal.normaliser(ops).drop_duplicates("ticker", keep="last")
    connus = connus[connus["ticker"] != ""]
    noms = dict(zip(connus["ticker"], connus["nom"]))
    c = st.columns(4)
    typ = c[0].selectbox("Type", journal.TYPES, key="op_type")
    d = c[1].date_input("Date", format="DD/MM/YYYY", key="op_date")
    if typ in ("ACHAT", "VENTE", "DIVIDENDE"):
        choix_tk = c[2].selectbox("Ligne", ["➕ Nouvelle ligne…"] + list(noms),
                                  format_func=lambda t: f"{noms.get(t) or t} ({t})" if t in noms else t, key="op_tk")
        if choix_tk.startswith("➕"):
            tk = c[3].text_input("Ticker Yahoo", key="op_newtk").strip().upper()
            nom = st.text_input("Nom", key="op_nom")
        else:
            tk, nom = choix_tk, noms.get(choix_tk, "")
    else:
        tk, nom = "", ""
    nouvelle = None
    if typ in ("ACHAT", "VENTE"):
        c = st.columns(4)
        qte = c[0].number_input("Quantité", min_value=0.0, step=1.0, key="op_q")
        prix = c[1].number_input("Cours d'exécution (€)", min_value=0.0, step=0.01, format="%.4f", key="op_p")
        est = frais.estimer(typ, qte, prix, tk, cfg, pd.Timestamp(d), ops)
        court = c[2].number_input("Courtage (€)", min_value=0.0, step=0.01, value=float(est["courtage"]),
                                  key=f"op_c_{typ}_{qte}_{prix}_{tk}", help="Pré-rempli avec l'estimation ; corrige avec l'avis d'opéré.")
        tx = c[3].number_input("TTF (€)", min_value=0.0, step=0.01, value=float(est["ttf"]), disabled=typ == "VENTE",
                               key=f"op_t_{typ}_{qte}_{prix}_{tk}",
                               help="0,4 % sur les achats d'actions françaises > 1 Md€ (coche-les dans Réglages).")
        if qte and prix:
            st.caption(f"Montant {eur(qte * prix)} · total {'débité' if typ == 'ACHAT' else 'crédité'} "
                       f"{eur(qte * prix + court + tx if typ == 'ACHAT' else qte * prix - court)}")
        nouvelle = {"date": d, "type": typ, "ticker": tk, "nom": nom, "quantite": qte, "prix": prix,
                    "courtage": court, "ttf": tx if typ == "ACHAT" else 0.0, "montant": 0.0, "note": ""}
    else:
        montant = st.number_input("Montant (€)", min_value=0.0, step=0.01, key="op_m",
                                  help={"DIVIDENDE": "Montant net crédité sur le compte espèces du PEA.",
                                        "FRAIS": "Droits de garde, frais divers…",
                                        "VERSEMENT": "Argent versé sur le PEA.",
                                        "RETRAIT": "Argent retiré du PEA."}[typ])
        nouvelle = {"date": d, "type": typ, "ticker": tk, "nom": nom, "quantite": 0.0, "prix": 0.0,
                    "courtage": 0.0, "ttf": 0.0, "montant": montant, "note": ""}
    if st.button("Ajouter", type="primary"):
        manque = (typ in ("ACHAT", "VENTE", "DIVIDENDE") and not tk) or \
                 (typ in ("ACHAT", "VENTE") and not (nouvelle["quantite"] and nouvelle["prix"])) or \
                 (typ not in ("ACHAT", "VENTE") and not nouvelle["montant"])
        if manque:
            st.error("Renseigne le ticker, la quantité et le cours (ou le montant).")
        else:
            data.sauver_operations(pd.concat([ops, pd.DataFrame([nouvelle])], ignore_index=True))
            st.cache_data.clear()
            st.success("Opération ajoutée.")
            st.rerun()

    st.subheader("Toutes les opérations")
    st.caption("Modifie ou supprime directement dans le tableau, puis enregistre.")
    edit = st.data_editor(
        ops.sort_values("date", ascending=False), num_rows="dynamic", hide_index=True, width="stretch",
        column_config={
            "date": st.column_config.DateColumn("Date", format="DD/MM/YYYY", required=True),
            "type": st.column_config.SelectboxColumn("Type", options=journal.TYPES, required=True),
            "ticker": st.column_config.TextColumn("Ticker"),
            "nom": st.column_config.TextColumn("Nom"),
            "quantite": st.column_config.NumberColumn("Qté", format="%g"),
            "prix": st.column_config.NumberColumn("Cours", format="%.4f"),
            "courtage": st.column_config.NumberColumn("Courtage", format="%.2f"),
            "ttf": st.column_config.NumberColumn("TTF", format="%.2f"),
            "montant": st.column_config.NumberColumn("Montant", format="%.2f"),
            "note": st.column_config.TextColumn("Note"),
        }, key="editeur_ops")
    c = st.columns(3)
    if c[0].button("💾 Enregistrer les modifications"):
        data.sauver_operations(edit)
        st.cache_data.clear()
        st.success("Enregistré.")
        st.rerun()
    export = journal.normaliser(ops).assign(date=lambda x: x["date"].dt.strftime("%Y-%m-%d"))
    c[1].download_button("⬇️ Exporter en CSV", export.to_csv(index=False).encode("utf-8"),
                         "operations.csv", "text/csv")
    c[2].caption("Pour importer un fichier (export Fortuneo ou CSV exporté ici) : section "
                 "« Importer un historique » en haut de cet onglet.")

# ================================================================== Réglages
with t_regl:
    st.subheader("Frais")
    with st.form("frais"):
        n = dict(cfg)
        n["formule"] = st.selectbox("Ta formule de courtage Fortuneo", frais.FORMULES,
                                    index=frais.FORMULES.index(cfg.get("formule", "Progress")),
                                    help="Starter : 1er ordre du mois ≤ 500 € offert, sinon 0,35 %. "
                                         "Progress : 4,90 € jusqu'à 3 000 €, puis 0,15 %. "
                                         "Trader Pro : 9,50 € jusqu'à 10 000 €, puis 0,10 %. "
                                         "Toujours plafonné à 0,5 % de l'ordre sur PEA.")
        c = st.columns(2)
        n["frais_fixe"] = c[0].number_input("Formule personnalisée : part fixe (€)", 0.0, value=float(cfg["frais_fixe"]))
        n["frais_pct"] = c[1].number_input("Formule personnalisée : part variable (%)", 0.0, value=float(cfg["frais_pct"]))
        tickers = sorted(set(an.journal.positions) | set(cfg.get("ttf_tickers", [])))
        n["ttf_tickers"] = st.multiselect(
            "Valeurs soumises à la TTF (0,4 % à l'achat)", tickers, default=[t for t in cfg.get("ttf_tickers", []) if t in tickers],
            help="Actions de sociétés françaises de plus d'1 Md€ de capitalisation (liste publiée chaque année "
                 "par l'administration fiscale). Les ETF n'y sont pas soumis.")
        n["montant_renfort"] = st.number_input("Montant simulé pour un renfort (€)", 100, 100000, int(borne(cfg["montant_renfort"], 100, 100000)), 100)
        if st.form_submit_button("Enregistrer"):
            data.sauver_config(n)
            st.cache_data.clear()
            st.rerun()

    st.subheader("Signaux")
    with st.form("reglages"):
        n = dict(cfg)
        n["stop_loss_pct"] = st.slider("Stop-loss : vendre à −X % sous le PRU", 5, 40, int(borne(cfg["stop_loss_pct"], 5, 40)))
        n["trailing_active_pct"] = st.slider("Stop suiveur : s'active après +X % de gain", 5, 50, int(borne(cfg["trailing_active_pct"], 5, 50)))
        n["trailing_stop_pct"] = st.slider("Stop suiveur : vendre après −X % depuis le plus haut", 3, 30, int(borne(cfg["trailing_stop_pct"], 3, 30)))
        n["take_profit_pct"] = st.slider("Objectif : alléger au-delà de +X % net de frais", 10, 100, int(borne(cfg["take_profit_pct"], 10, 100)))
        n["renfort_pct"] = st.slider("Renfort : envisager à partir de −X % sous le PRU", 3, 30, int(borne(cfg["renfort_pct"], 3, 30)))
        n["rsi_haut"] = st.slider("RSI sur-achat", 60, 90, int(borne(cfg["rsi_haut"], 60, 90)))
        n["rsi_bas"] = st.slider("RSI survente", 10, 40, int(borne(cfg["rsi_bas"], 10, 40)))
        n["ecart_moyenne_pct"] = st.slider(
            "Cours moyen 3/6/12 mois : acheter à −X % sous la moyenne, vendre à +X % au-dessus", 1, 30,
            int(borne(cfg["ecart_moyenne_pct"], 1, 30)),
            help="Chaque période (3, 6 et 12 mois) où le cours s'écarte d'au moins X % de sa moyenne "
                 "ajoute un point vers RENFORCER (sous la moyenne) ou vers ALLÉGER (au-dessus).")
        n["historique"] = st.selectbox("Historique minimal chargé", ["1y", "2y", "5y"],
                                       index=["1y", "2y", "5y"].index(cfg["historique"]))
        if st.form_submit_button("Enregistrer"):
            data.sauver_config(n)
            st.cache_data.clear()
            st.rerun()

    st.subheader("Ton PEA")
    with st.form("pea"):
        d_ouv = st.date_input("Date d'ouverture du PEA (sur ton espace Fortuneo)", format="DD/MM/YYYY",
                              value=pd.Timestamp(cfg["date_ouverture"]).date() if cfg.get("date_ouverture") else None)
        if st.form_submit_button("Enregistrer"):
            data.sauver_config(cfg | {"date_ouverture": d_ouv.isoformat() if d_ouv else None})
            st.rerun()

    st.subheader("Notifications et rapport mail")
    st.caption("Les envois sont faits par le conteneur pea-rapport, le seul à détenir les paramètres de "
               "messagerie et de Home Assistant : l'appli exposée sur Internet n'a aucun de ces secrets.")
    planif = rapport._lire(rapport.ETAT_PLANIF, {})
    vu = pd.to_datetime(planif.get("vu")) if planif.get("vu") else None
    if vu is None or (pd.Timestamp.now(tz=vu.tz) - vu).total_seconds() > 600:
        st.warning("Le conteneur pea-rapport ne répond pas (aucune activité depuis 10 minutes). "
                   "Vérifie qu'il tourne dans Container Manager.")
    else:
        mode_n = {"webhook": "webhook Home Assistant ✅", "jeton": "jeton Home Assistant ⚠️ (passe au webhook, "
                  "voir le README)", "aucun": "non configurées"}[planif.get("notif_mode", "aucun")]
        st.write(f"**Notifications :** {mode_n}. Vérification des signaux toutes les "
                 f"{planif.get('alertes_intervalle', 30)} min pendant la séance.")
        st.write(f"**Rapport mail :** " + (f"à {planif.get('mail_destinataire')} chaque jour de bourse à "
                 f"{planif.get('rapport_heure')}." if planif.get("mail_configure") else "non configuré."))
    c = st.columns(2)
    if c[0].button("🔔 Tester les notifications"):
        rapport.demander("test_notification")
        st.success("Demande enregistrée : la notification part dans la minute.")
    if c[1].button("📧 Envoyer le rapport maintenant"):
        rapport.demander("rapport")
        st.success("Demande enregistrée : le mail part dans la minute.")
    for cle_r, txt in planif.get("resultats", {}).items():
        st.caption(("Test des notifications" if cle_r == "test_notification" else "Rapport") + f" : {txt}")

    st.subheader("Mise à jour")
    st.write(f"Version installée : **{version}**")
    if st.button("Vérifier maintenant"):
        release.clear()
        rel = release()
    if rel is None:
        st.caption(f"Impossible de joindre GitHub ({maj.DEPOT}) ou aucune version publiée.")
    elif maj.mise_a_jour_disponible(version, rel["version"]):
        st.success(f"Version **{rel['version']}** disponible (publiée le {rel['date']}).")
        if rel["notes"]:
            with st.expander("Nouveautés"):
                st.markdown(rel["notes"])
        if maj.watchtower_configure():
            if st.button("⬆️ Installer la mise à jour", type="primary"):
                try:
                    st.info(maj.lancer_watchtower())
                except Exception:
                    st.info("Mise à jour lancée : l'appli redémarre, recharge la page dans une minute.")
        else:
            st.write("Pour l'installer : Container Manager → **Projet** → `pea-tracker` → **Action** → "
                     "**Arrêter**, puis **Image** → `ghcr.io/" + maj.DEPOT + "` → **Mettre à jour**, puis "
                     "relance le projet. Ou active Watchtower (voir le README) pour un bouton ici.")
    else:
        st.write(f"✅ À jour (dernière version publiée : {rel['version']}).")

    st.subheader("Sécurité")
    m = auth.mode()
    if m == "google":
        st.write(f"Connexion par compte Google. Comptes autorisés : {', '.join(sorted(auth.emails_autorises())) or 'aucun'}.")
    elif m == "motdepasse":
        st.write("Connexion par mot de passe" + (" et code à 6 chiffres." if os.environ.get("AUTH_TOTP_SECRET") else
                 " **sans code à 6 chiffres** : ajoute AUTH_TOTP_SECRET pour plus de sécurité."))
    else:
        st.warning("Aucune authentification : n'expose pas l'appli sur Internet dans cet état. "
                   "Génère ta configuration ci-dessous (ou choisis la connexion Google, voir le README).")
        with st.form("generer_auth"):
            a = st.text_input("Mot de passe (12 caractères minimum)", type="password")
            b = st.text_input("Confirme", type="password")
            go_ = st.form_submit_button("Générer")
        if go_:
            if len(a) < 12:
                st.error("12 caractères minimum.")
            elif a != b:
                st.error("Les deux saisies diffèrent.")
            else:
                secret = auth.nouveau_secret_totp()
                st.write("1. Scanne ce QR code avec ton appli d'authentification "
                         "(Google Authenticator, Microsoft Authenticator, Bitwarden…) :")
                import io
                import qrcode
                buf = io.BytesIO()
                qrcode.make(auth.uri_totp(secret)).save(buf, format="PNG")
                st.image(buf.getvalue(), width=220)
                st.caption(f"Ou saisis la clé à la main : {secret}")
                st.write("2. Ajoute ces lignes dans `app.env`, puis arrête et redémarre le projet :")
                st.code(f"AUTH_MODE=motdepasse\nAUTH_PASSWORD_HASH={auth.encoder_hachage(auth.hacher(a))}\n"
                        f"AUTH_TOTP_SECRET={secret}", language="bash")
                st.caption("Le mot de passe n'est ni stocké ni envoyé : seul son hachage Argon2 apparaît ici.")
