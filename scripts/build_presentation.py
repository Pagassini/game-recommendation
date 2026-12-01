"""Gera gráficos reproduzíveis e um PDF de apresentação a partir das evidências públicas."""

import json
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

ROOT = Path(__file__).resolve().parents[1]
FIGURES = ROOT / "docs/figures"
NAVY = "#14283F"
TEAL = "#177E89"
GRAY = "#8393A5"
AMBER = "#B96A24"
BG = "#F6F8FB"


def charts(metrics):
    FIGURES.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 14,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.labelcolor": NAVY,
            "text.color": NAVY,
            "axes.edgecolor": GRAY,
        }
    )

    def save(fig, name):
        fig.tight_layout(pad=1.4)
        for suffix in ["png", "svg"]:
            fig.savefig(
                FIGURES / f"{name}.{suffix}", dpi=180, facecolor="white", bbox_inches="tight"
            )
        plt.close(fig)

    trials = metrics["v2_validation"]
    values = [
        max(t["validation"]["ndcg_at_10"] for t in trials if t["algorithm"] == a)
        for a in ["popularity", "item_knn", "ease"]
    ]
    fig, ax = plt.subplots(figsize=(9, 4.6))
    bars = ax.barh(
        ["Frequência", "KNN histórico", "EASE"], values, color=[GRAY, GRAY, TEAL], height=0.55
    )
    ax.invert_yaxis()
    ax.set_xlim(0, 0.39)
    ax.set_xlabel("NDCG@10 - validação v2 (2.000 usuários)")
    for b, v in zip(bars, values):
        ax.text(v + 0.006, b.get_y() + b.get_height() / 2, f"{v:.4f}", va="center")
    save(fig, "comparacao-historica")
    audit = metrics["v3_historical_audit"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.5))
    for ax, key, label, scale in [
        (axes[0], "ndcg_at_10", "NDCG@10", 1),
        (axes[1], "recall_at_10", "Recall@10 (%)", 100),
    ]:
        vals = [audit["frequency"][key] * scale, audit["ease"][key] * scale]
        bars = ax.bar(["Frequência", "EASE"], vals, color=[GRAY, TEAL], width=0.55)
        ax.set_ylabel(label)
        ax.set_ylim(0, max(vals) * 1.3)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + max(vals) * 0.04, f"{v:.2f}", ha="center")
    save(fig, "auditoria-historica")
    ranks = np.arange(1, 11)
    discounts = 1 / np.log2(ranks + 1)
    fig, ax = plt.subplots(figsize=(9, 4.5))
    ax.plot(ranks, discounts, "o-", color=TEAL, lw=2.5)
    ax.scatter([12], [0], color=AMBER, s=65)
    ax.set_xticks([1, 2, 3, 5, 7, 10, 12], ["1", "2", "3", "5", "7", "10", "Fora do\ntop 10"])
    ax.set_xlim(0.5, 12.8)
    ax.tick_params(axis="x", labelsize=11)
    ax.set_ylim(-0.03, 1.15)
    ax.set_xlabel("Posição do único jogo ocultado")
    ax.set_ylabel("NDCG@10 do usuário")
    for rank in [1, 2, 10]:
        v = 1 / np.log2(rank + 1)
        ax.annotate(f"{v:.3f}", (rank, v), xytext=(8, 13), textcoords="offset points")
    save(fig, "ndcg-explicado")
    data = metrics["data"]
    fig, ax = plt.subplots(figsize=(9, 4.6))
    vals = [data["source_pairs"], data["eligible_pairs"]]
    bars = ax.barh(
        ["Pares de origem", "Pares canônicos elegíveis"], vals, color=[GRAY, TEAL], height=0.5
    )
    ax.invert_yaxis()
    ax.set_xlim(0, 150000)
    ax.set_xlabel("Pares usuário-jogo")
    for b, v in zip(bars, vals):
        ax.text(v + 2000, b.get_y() + b.get_height() / 2, f"{v:,}".replace(",", "."), va="center")
    save(fig, "curadoria")
    cohorts = audit["cohorts"]
    keys = ["up_to_5_known_games", "6_to_20", "over_20"]
    vals = [cohorts[k]["ndcg_at_k"] for k in keys]
    fig, ax = plt.subplots(figsize=(9, 4.6))
    bars = ax.bar(
        ["Até 5 jogos", "6 a 20 jogos", "Mais de 20 jogos"],
        vals,
        color=[TEAL, TEAL, AMBER],
        width=0.55,
    )
    ax.set_ylim(0, 0.65)
    ax.set_ylabel("NDCG@10")
    ax.set_xlabel("Histórico conhecido na auditoria v3")
    for b, v, k in zip(bars, vals, keys):
        ax.text(
            b.get_x() + b.get_width() / 2,
            v + 0.02,
            f"{v:.3f}\nn={cohorts[k]['users']}",
            ha="center",
        )
    save(fig, "coortes")
    comparison = metrics["v3_promotion"]["comparison"]
    delta = comparison["ndcg_delta"]
    low = comparison["ndcg_delta_ci_low"]
    high = comparison["ndcg_delta_ci_high"]
    fig, ax = plt.subplots(figsize=(9, 3.8))
    ax.axvline(0, color=GRAY, ls="--")
    ax.errorbar(
        delta,
        0,
        xerr=[[delta - low], [high - delta]],
        fmt="o",
        color=AMBER,
        markersize=10,
        capsize=8,
        lw=3,
    )
    ax.set_xlim(-0.02, 0.012)
    ax.set_ylim(-0.6, 0.6)
    ax.set_yticks([])
    ax.set_xlabel("Delta NDCG@10: candidato híbrido menos EASE")
    ax.text(delta, 0.26, f"{delta:.5f}", ha="center", fontsize=17)
    ax.text(0, -0.4, "Zero: sem diferença média", ha="center", fontsize=12)
    save(fig, "experimento-rejeitado")
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.7), gridspec_kw={"width_ratios": [1.15, 1]})
    x = np.array([[1, 0, 1, 0, 0], [0, 1, 0, 1, 1], [1, 1, 0, 0, 1], [1, 1, 0, 0, 0]])
    axes[0].imshow(x, cmap="GnBu", vmin=0, vmax=1, aspect="auto")
    axes[0].set_xticks(range(5), list("ABCDE"))
    axes[0].set_yticks(range(4), ["U1", "U2", "U3", "U4"])
    axes[0].set_xlabel("Jogos")
    axes[0].set_title("Presença na biblioteca")
    for i in range(4):
        for j in range(5):
            axes[0].text(
                j, i, str(x[i, j]), ha="center", va="center", color="white" if x[i, j] else NAVY
            )
    axes[1].barh(["A contribui", "B contribui"], [0.20, -0.05], color=[TEAL, AMBER], height=0.5)
    axes[1].axvline(0, color=GRAY)
    axes[1].set_xlim(-0.10, 0.26)
    axes[1].invert_yaxis()
    axes[1].set_title("Score de E para U4 = 0,15")
    axes[1].set_xlabel("Contribuição ao score")
    save(fig, "exemplo-ease")


def build():
    metrics = json.loads((ROOT / "docs/evidence/metrics.json").read_text(encoding="utf-8"))
    charts(metrics)
    output = ROOT / "output/pdf/apresentacao-ease.pdf"
    output.parent.mkdir(parents=True, exist_ok=True)
    for name, weight in [("Body", "normal"), ("Bold", "bold")]:
        path = font_manager.findfont(
            font_manager.FontProperties(family="DejaVu Sans", weight=weight)
        )
        pdfmetrics.registerFont(TTFont(name, path))
    width, height = 960, 540
    c = canvas.Canvas(str(output), pagesize=(width, height), pageCompression=1)
    c.setTitle("Recomendação de jogos com EASE - apresentação técnica")
    c.setAuthor("Game Recommendation")
    count = 0

    def para(text, x, y, w, size=18, max_height=360, color=NAVY, bold=False):
        style = ParagraphStyle(
            "p",
            fontName="Bold" if bold else "Body",
            fontSize=size,
            leading=size * 1.38,
            textColor=HexColor(color),
            spaceAfter=0,
        )
        p = Paragraph(text.replace("\n", "<br/>"), style)
        _, h = p.wrap(w, max_height)
        if h > max_height:
            raise ValueError("Texto excede a área da página: " + text[:70])
        p.drawOn(c, x, height - y - h)
        return h

    def page(
        title,
        eyebrow="EASE | documentação para apresentação",
        source="Fonte: evidências agregadas do projeto.",
    ):
        nonlocal count
        count += 1
        c.setFillColor(HexColor(BG))
        c.rect(0, 0, width, height, fill=1, stroke=0)
        para(eyebrow.upper(), 42, 22, 850, 10, color=TEAL, bold=True)
        para(title, 42, 48, 875, 30, max_height=80, bold=True)
        c.setFillColor(HexColor(GRAY))
        c.setFont("Body", 9)
        c.drawString(42, 20, source)
        c.drawRightString(918, 20, f"{count:02d}")

    def notes(items, x=44, y=138, w=275, size=17):
        for text in items:
            h = para(text, x, y, w, size, max_height=360 - y + 138)
            y += h + 17

    def image(name, x=345, y=145, w=565, h=320):
        c.drawImage(
            str(FIGURES / f"{name}.png"),
            x,
            height - y - h,
            width=w,
            height=h,
            preserveAspectRatio=True,
            anchor="c",
            mask="auto",
        )

    page(
        "Recomendação de jogos com EASE",
        source="Projeto de portfólio em Databricks Free Edition. Implementação atual: 0.4.0.",
    )
    para(
        "Um único modelo linear. Uma única pipeline.\nResultados explicáveis e reproduzíveis.",
        44,
        150,
        840,
        26,
        max_height=100,
    )
    for x, value, label in [
        (44, "3.190", "jogos elegíveis"),
        (273, "12.393", "usuários na origem"),
        (502, "123.930", "recomendações"),
        (731, "0,3887", "NDCG@10 histórico"),
    ]:
        para(value, x, 302, 200, 28, bold=True)
        para(label, x, 350, 200, 13)
    para(
        "O objetivo é sugerir jogos ainda ausentes da biblioteca. "
        "A avaliação usa dados históricos; "
        "não mede satisfação futura.",
        44,
        424,
        850,
        17,
        max_height=60,
    )
    c.showPage()
    page("Dados e curadoria: recomendar somente jogos")
    notes(
        [
            "Steam 200k: compras e horas, sem datas de interação.",
            "Registro de 2019 + snapshot PICS: identidade por appid e tipo do produto.",
            "43.453 pares excluídos; 5 pares consolidados por equivalência de edição.",
        ]
    )
    image("curadoria")
    c.showPage()
    page("Uma pipeline, quatro responsabilidades")
    labels = [
        ("1", "FEATURES", "Validar e materializar\ncatálogo + interações"),
        ("2", "TREINAR EASE", "Avaliar, conferir qualidade\ne salvar os pesos"),
        ("3", "RECOMENDAR", "Gerar o ranking batch\npara todos os usuários"),
        ("4", "PUBLICAR", "Explicar, validar\ne ativar a release"),
    ]
    for i, (n, label, body) in enumerate(labels):
        x = 44 + i * 229
        c.setFillColor(HexColor("#FFFFFF"))
        c.roundRect(x, 235, 211, 155, 10, fill=1, stroke=0)
        para(n, x + 16, 166, 180, 30, color=TEAL, bold=True)
        para(label, x + 16, 215, 185, 15, bold=True)
        para(body, x + 16, 252, 180, 13, max_height=75)
    para("Job estável: game-recommendation-dev", 44, 354, 850, 22, bold=True)
    para(
        "Versões ficam nas tags e nos artefatos. O dashboard consulta a saída publicada e não "
        "precisa de outra pipeline de cálculo.",
        44,
        404,
        850,
        19,
        max_height=80,
    )
    c.showPage()
    page(
        "O que o EASE aprende?",
        source="Exemplo didático. Bibliotecas e pesos desta figura são fictícios.",
    )
    notes(
        [
            "Cada linha representa uma pessoa; cada coluna, um jogo.",
            "1 = presença na biblioteca. 0 = ausência de interação observada.",
            "Os pesos entre jogos podem aumentar ou reduzir a pontuação.",
        ]
    )
    image("exemplo-ease", w=575, h=315)
    c.showPage()
    page(
        "Como ele produz as dez sugestões",
        source="Modelo linear EASE: Steck, WWW 2019. https://arxiv.org/abs/1905.03375",
    )
    notes(
        [
            "Entrada: lista de jogos que a pessoa já possui.",
            "Cálculo: soma dos pesos desses jogos para cada candidato.",
            "Saída: os dez candidatos válidos de maior pontuação.",
        ],
        w=390,
        size=20,
    )
    para(
        "score(u, j) = soma dos pesos\ndos jogos conhecidos para j",
        493,
        164,
        410,
        23,
        max_height=120,
        color=TEAL,
        bold=True,
    )
    para(
        "Lambda = 100\nRegularização controla a intensidade dos pesos e ajuda a evitar ajuste "
        "excessivo aos dados.",
        493,
        306,
        410,
        18,
        max_height=150,
    )
    c.showPage()
    page("O que entra e o que fica como contexto")
    notes(
        [
            "O modelo ativo usa interação binária por usuário e jogo canônico.",
            "Horas e detalhes de compra/play aparecem no dashboard como contexto.",
            "Gêneros e tags foram testados historicamente, mas não fazem parte do EASE ativo.",
        ],
        w=410,
        size=20,
    )
    para("Quando falta histórico", 520, 155, 375, 25, bold=True)
    para(
        "Uma regra de frequência preenche a lista. "
        "É fallback, sem justificativa pessoal inventada. "
        "Ela também serve de referência estatística na avaliação.",
        520,
        215,
        370,
        20,
        max_height=190,
    )
    para(
        "Fallback em 7,68% das recomendações publicadas.", 520, 408, 370, 17, color=TEAL, bold=True
    )
    c.showPage()
    page("Como a avaliação foi organizada")
    para(
        "Usuários com pelo menos cinco jogos fornecem um alvo de validação e um de auditoria. "
        "O split é determinístico e jogos já conhecidos são excluídos do ranking.",
        44,
        143,
        850,
        20,
        max_height=100,
    )
    for x, value, label in [
        (44, "2.437", "usuários de\ndesenvolvimento"),
        (345, "576", "usuários de\nconfirmação"),
        (646, "3.013", "usuários da\nauditoria histórica"),
    ]:
        para(value, x, 292, 270, 34, color=TEAL, bold=True)
        para(label, x, 344, 270, 17, max_height=80)
    para(
        "A base já foi explorada em versões anteriores. Estas métricas não são de um teste "
        "externo novo e não simulam compras futuras.",
        44,
        430,
        850,
        17,
        max_height=65,
    )
    c.showPage()
    page(
        "NDCG@10: acertar cedo vale mais",
        source=(
            "Definição: scikit-learn, ndcg_score. "
            "Exemplo válido para um único alvo relevante por usuário."
        ),
    )
    notes(
        [
            "Um alvo relevante ocultado por pessoa.",
            "NDCG@10 considera presença e posição desse alvo na lista.",
            "0,3887 é uma pontuação média normalizada, não 38,87% de acerto.",
        ]
    )
    image("ndcg-explicado")
    c.showPage()
    page(
        "Por que o EASE foi escolhido?",
        source="Comparação histórica v2: mesmo catálogo, protocolo e 2.000 usuários de validação.",
    )
    notes(
        [
            "O EASE venceu a regra de frequência e o melhor KNN daquela rodada.",
            "A escolha foi baseada na validação.",
            "O código atual contém somente EASE; o gráfico preserva evidência histórica.",
        ]
    )
    image("comparacao-historica")
    c.showPage()
    page(
        "Resultado offline na auditoria histórica",
        source="Auditoria v3, 3.013 usuários. Comparação entre estratégias no mesmo protocolo.",
    )
    notes(
        [
            "EASE: NDCG@10 = 0,3887; Recall@10 = 51,64%.",
            "Frequência: NDCG@10 = 0,1308; Recall@10 = 23,86%.",
            "Recall: para cerca de 52 em cada 100 usuários, o jogo ocultado apareceu entre os dez.",
        ]
    )
    image("auditoria-historica", w=575)
    c.showPage()
    page("A média não explica todos os perfis")
    notes(
        [
            "O resultado cai em bibliotecas maiores.",
            "As coortes ajudam a identificar onde melhorar.",
            "Usuários com menos de cinco jogos na origem não têm alvos neste protocolo principal.",
        ]
    )
    image("coortes")
    c.showPage()
    page(
        "Um experimento que não foi aprovado",
        source=(
            "Experimento histórico v3: híbrido contra EASE, "
            "576 usuários de confirmação, IC pareado de 95%."
        ),
    )
    notes(
        [
            "O híbrido ficou à frente na seleção, mas não confirmou ganho.",
            "Delta NDCG = -0,00448. O intervalo inclui zero.",
            "A decisão foi manter EASE com lambda 100. Não houve ganho de relevância demonstrado.",
        ]
    )
    image("experimento-rejeitado", h=290)
    c.showPage()
    page("Publicação com rastreabilidade")
    notes(
        [
            "Hashes dos dados e do artefato; versões Delta fixadas por execução.",
            "Ranking e explicações ficam prontos antes da ativação.",
            "Ponteiro condicional impede publicação baseada em referência obsoleta.",
        ],
        w=410,
        size=19,
    )
    para("Artefato EASE", 520, 146, 370, 24, bold=True)
    para(
        "weights.npz\ncounts.npy\nmodel.json\ninput_contract.json\nintegrity.json",
        520,
        199,
        370,
        19,
        max_height=190,
    )
    para(
        "Rollback pré-validado e janela Delta de 90 dias. A refatoração exige equivalência "
        "das recomendações antes de ativar.",
        520,
        400,
        370,
        16,
        max_height=80,
    )
    c.showPage()
    page("Executar em outro ambiente")
    notes(
        [
            "Python 3.12 + ambiente virtual.",
            "Dados baixados das fontes públicas e conferidos por SHA-256.",
            "Features, treino e batch rodam localmente sem Databricks.",
        ],
        w=375,
        size=20,
    )
    para("Após ativar o ambiente virtual:", 475, 143, 435, 14, bold=True)
    para(
        "python -m pip install .\npython -m scripts.smoke\npython -m scripts.download_data",
        475,
        195,
        435,
        16,
        max_height=160,
    )
    para(
        "No Databricks: um Job estável por ambiente. OAuth é configurado no destino; "
        "hostname, IDs e tokens não ficam no código.",
        475,
        369,
        430,
        18,
        max_height=100,
    )
    c.showPage()
    page("Como apresentar e compartilhar o projeto")
    para(
        "“O sistema aprende associações entre jogos presentes nas bibliotecas. Usa essas "
        "associações para ordenar jogos ainda não possuídos e entrega explicações baseadas "
        "nas parcelas do score.”",
        44,
        140,
        850,
        25,
        max_height=150,
        color=TEAL,
        bold=True,
    )
    para(
        "GitHub guarda código, testes, configuração e documentação. Dados brutos, bibliotecas "
        "pessoais, credenciais e estados do workspace ficam fora do repositório.",
        44,
        321,
        850,
        20,
        max_height=90,
    )
    para(
        "Limite da conclusão: bom benchmark e piloto controlado. Aprovação para uso amplo "
        "exige dados recentes e feedback real sobre as sugestões.",
        44,
        430,
        850,
        17,
        max_height=65,
    )
    c.showPage()
    page(
        "Fontes e leitura complementar",
        source=(
            "Gráficos reproduzíveis: scripts/build_presentation.py. "
            "Números: docs/evidence/metrics.json."
        ),
    )
    refs = [
        ("Método EASE", "https://arxiv.org/abs/1905.03375"),
        ("Interações Steam 200k", "https://www.kaggle.com/datasets/tamber/steam-video-games"),
        ("Registro Steam Store 2019", "https://www.kaggle.com/datasets/nikdavis/steam-store-games"),
        ("Tipos de aplicativos PICS", "https://github.com/Austrum-lab/steam-appdb"),
        (
            "NDCG",
            "https://scikit-learn.org/stable/modules/generated/sklearn.metrics.ndcg_score.html",
        ),
    ]
    y = 143
    for title, url in refs:
        para(title, 44, y, 850, 17, bold=True)
        para(url, 44, y + 28, 850, 12, max_height=45)
        y += 66
    c.showPage()
    c.save()
    # Cópia versionável no repositório; output/ contém a entrega local e QA fica em tmp/.
    shutil.copy2(output, ROOT / "docs/apresentacao-ease.pdf")
    import pymupdf

    qa = ROOT / "tmp/pdfs"
    qa.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(output) as document:
        for i, page_obj in enumerate(document):
            page_obj.get_pixmap(matrix=pymupdf.Matrix(1.4, 1.4)).save(qa / f"page-{i + 1:02}.png")
        print(json.dumps({"pdf": str(output), "pages": len(document), "charts": 7}))


if __name__ == "__main__":
    build()
