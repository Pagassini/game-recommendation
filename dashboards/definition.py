"""Definição AI/BI nativa, reproduzível, com filtro de usuário entre páginas."""

PREFIX = "workspace.game_recommendation_dev_serving."


def fields_query(dataset, fields, *, aggregate=False):
    return {
        "name": "main_query",
        "query": {
            "datasetName": dataset,
            "fields": [{"name": k, "expression": expr} for k, expr in fields],
            "disaggregated": not aggregate,
        },
    }


def place(widget, x, y, w, h):
    return {"widget": widget, "position": {"x": x, "y": y, "width": w, "height": h}}


def text(name, content, y, height=2):
    return place({"name": name, "multilineTextboxSpec": {"lines": [content]}}, 0, y, 12, height)


def number(places=0):
    return {
        "type": "number-plain",
        "abbreviation": "none",
        "decimalPlaces": {"type": "max", "places": places},
    }


def counter(name, field, title, x, y, *, dataset="users", aggregation="SUM", places=0):
    return place(
        {
            "name": name,
            "queries": [
                fields_query(dataset, [(field, f"{aggregation}(`{field}`)")], aggregate=True)
            ],
            "spec": {
                "version": 2,
                "widgetType": "counter",
                "encodings": {
                    "value": {"fieldName": field, "displayName": title, "format": number(places)}
                },
                "frame": {"showTitle": True, "title": title},
            },
        },
        x,
        y,
        4,
        2,
    )


def table(name, dataset, columns, y, height=6, title=None):
    specs = []
    for field, label, fmt in columns:
        col = {"fieldName": field, "displayName": label}
        if isinstance(fmt, int):
            col["format"] = number(fmt)
        if fmt == "link":
            col["link"] = {"templatedURL": "{{@}}"}
        specs.append(col)
    query = fields_query(dataset, [(k, f"`{k}`") for k, _, _ in columns])
    order = (
        "publication_id"
        if dataset == "health"
        else "rank"
        if dataset in {"recommendations", "contributions"}
        else "hours"
    )
    query["query"]["orders"] = [
        {"expression": f"`{order}`", "direction": "ASC" if order == "rank" else "DESC"}
    ]
    return place(
        {
            "name": name,
            "queries": [query],
            "spec": {
                "version": 2,
                "widgetType": "table",
                "encodings": {"columns": specs},
                "frame": {
                    "showTitle": True,
                    "title": title
                    or {
                        "recommendations": "10 jogos recomendados — ordem do ranking",
                        "contributions": "Jogos do histórico que influenciaram cada indicação",
                        "library": "Jogos elegíveis: compra e atividade registradas",
                        "ignored": "Histórico ignorado pelo modelo — catálogo / versões / extras",
                        "health": "Versão ativa e decisão de promoção",
                    }[dataset],
                },
            },
        },
        0,
        y,
        12,
        height,
    )


def definition(prefix=PREFIX):
    queries = {
        "users": f"SELECT * FROM {prefix}dashboard_user_summary",
        "recommendations": f"SELECT * FROM {prefix}dashboard_recommendations "
        "ORDER BY dataset_user_id,rank",
        "contributions": f"SELECT * FROM {prefix}dashboard_contributions "
        "ORDER BY dataset_user_id,rank,position",
        "library": f"""SELECT *, CASE WHEN purchased=1 THEN 'Sim' ELSE 'Não' END AS purchase_label,
            CASE WHEN played=1 THEN 'Sim' ELSE 'Não' END AS play_label,
            CASE WHEN played=1 AND purchased=1 THEN 'Compra + play'
                 WHEN played=1 THEN 'Play sem registro de compra'
                 ELSE 'Compra sem registro de play' END AS status
            FROM {prefix}dashboard_game_library ORDER BY dataset_user_id,hours DESC,game_title""",
        "ignored": f"""SELECT *, CASE WHEN purchased=1 THEN 'Sim' ELSE 'Não' END AS purchase_label,
            CASE WHEN played=1 THEN 'Sim' ELSE 'Não' END AS play_label
            FROM {prefix}dashboard_ignored_library
            ORDER BY dataset_user_id,hours DESC,source_title""",
        "hours": f"""SELECT * FROM (SELECT dataset_user_id,game_title,hours,
            row_number() OVER(PARTITION BY dataset_user_id
                              ORDER BY hours DESC,game_title) AS hours_rank
            FROM {prefix}dashboard_game_library WHERE played=1) WHERE hours_rank<=15""",
        "health": f"""SELECT m.publication_id,m.feature_snapshot_id,m.created_at,
            get_json_object(metrics_json,'$.model_algorithm') AS model_algorithm,
            CASE get_json_object(metrics_json,'$.promotion_decision')
              WHEN 'retain_incumbent' THEN 'Mantida a configuração aprovada'
              WHEN 'equivalent_refactor' THEN 'Refatoração EASE equivalente'
              WHEN 'bootstrap' THEN 'Primeiro modelo EASE aprovado'
              ELSE 'Candidato promovido' END AS promotion_decision,
            CAST(get_json_object(metrics_json,'$.rows') AS BIGINT) AS recommendations,
            CAST(get_json_object(metrics_json,'$.users') AS BIGINT) AS users,
            100*CAST(get_json_object(metrics_json,'$.fallback_fraction') AS DOUBLE) AS fallback_pct,
            100*CAST(get_json_object(metrics_json,'$.catalog_coverage') AS DOUBLE) AS coverage_pct,
            100*CAST(get_json_object(metrics_json,'$.excluded_pair_fraction') AS DOUBLE)
              AS excluded_pct,
            CAST(get_json_object(metrics_json,'$.confirmation_ndcg_delta') AS DOUBLE) AS ndcg_delta,
            CAST(get_json_object(metrics_json,'$.confirmation_ndcg_ci_low') AS DOUBLE)
              AS ndcg_ci_low,
            CAST(get_json_object(metrics_json,'$.max_score_error') AS DOUBLE) AS max_score_error
            FROM {prefix}publication_monitoring_versions m
            JOIN (SELECT DISTINCT publication_id FROM {prefix}user_game_recommendations) r
            ON m.publication_id=r.publication_id""",
    }
    datasets = [{"name": k, "displayName": k, "queryLines": [v]} for k, v in queries.items()]
    filter_queries = [
        {
            "name": "user_" + name,
            "query": {
                "datasetName": name,
                "fields": [{"name": "dataset_user_id", "expression": "`dataset_user_id`"}],
                "disaggregated": False,
            },
        }
        for name in queries
        if name != "health"
    ]
    user_filter = {
        "name": "user_selector",
        "queries": filter_queries,
        "spec": {
            "version": 2,
            "widgetType": "filter-single-select",
            "encodings": {
                "fields": [
                    {
                        "fieldName": "dataset_user_id",
                        "displayName": "Usuário da amostra",
                        "queryName": "user_" + name,
                    }
                    for name in queries
                    if name != "health"
                ]
            },
            "selection": {
                "defaultSelection": {
                    "values": {"dataType": "STRING", "values": [{"value": "151603712"}]}
                }
            },
            "frame": {"showTitle": True, "title": "Usuário da amostra (pesquise o ID)"},
        },
    }
    recs = [
        text(
            "rec_header",
            "# Descobrir o próximo jogo\n\n"
            "Selecione um usuário no filtro superior. **Somente jogos aprovados** e ainda ausentes "
            "do histórico. Dados da amostra Steam 200k; "
            "não representam a biblioteca atual da Steam.",
            0,
            2,
        ),
        counter("known_games", "eligible_games", "Jogos no histórico do modelo", 0, 2),
        counter("played", "played_games", "Jogos com registro de play", 4, 2),
        counter("excluded", "ignored_items", "Itens ignorados pelo modelo", 8, 2),
        table(
            "rec_table",
            "recommendations",
            [
                ("dataset_user_id", "Usuário", None),
                ("rank", "#", 0),
                ("game_title", "Jogo", None),
                ("method", "Método", None),
                ("score", "Score", 4),
                ("explanation", "Principais motivos", None),
                ("popularity_users", "Usuários da base com o jogo", 0),
                ("store_url", "Steam", "link"),
            ],
            4,
            6,
        ),
        text(
            "explain_note",
            "## Por que estes jogos?\n\n"
            "Abaixo: até **3 contribuições positivas** e **2 negativas** por recomendação do EASE. "
            "São parcelas do score, não prova de gosto ou causalidade. Compra e play entram como "
            "presença binária; **horas não são peso do modelo**. Popularidade não recebe motivo "
            "individual inventado. O score não é probabilidade.",
            10,
            3,
        ),
        place(
            {
                "name": "recommended_game_selector",
                "queries": [
                    {
                        "name": "game_options",
                        "query": {
                            "datasetName": "contributions",
                            "fields": [
                                {"name": "recommended_game", "expression": "`recommended_game`"}
                            ],
                            "disaggregated": False,
                        },
                    }
                ],
                "spec": {
                    "version": 2,
                    "widgetType": "filter-multi-select",
                    "encodings": {
                        "fields": [{"fieldName": "recommended_game", "queryName": "game_options"}]
                    },
                    "frame": {"showTitle": True, "title": "Detalhar recomendação (opcional)"},
                },
            },
            0,
            13,
            12,
            2,
        ),
        table(
            "contributions_table",
            "contributions",
            [
                ("rank", "# indicação", 0),
                ("recommended_game", "Jogo recomendado", None),
                ("history_game", "Jogo presente no histórico", None),
                ("direction", "Efeito", None),
                ("contribution", "Contribuição ao score", 5),
                ("purchased", "Compra registrada", None),
                ("played", "Play registrado", None),
                ("hours", "Horas registradas", 1),
            ],
            15,
            9,
        ),
    ]
    library = [
        text(
            "library_header",
            "# Biblioteca e atividade\n\n"
            "O mesmo usuário selecionado na aba Recomendações. "
            "**purchase** é registro de aquisição "
            "e pode incluir jogos gratuitos; **play** é registro de atividade. Não há datas dos "
            "eventos na base. Ausência de play não prova que a pessoa nunca jogou.",
            0,
            2,
        ),
        counter("purchased", "purchased_games", "Jogos com registro de compra", 0, 2),
        counter("played_library", "played_games", "Jogos com registro de play", 4, 2),
        counter("purchase_only", "purchase_only", "Compra sem play na base", 8, 2),
        place(
            {
                "name": "hours_chart",
                "queries": [
                    fields_query(
                        "hours",
                        [("game_title", "`game_title`"), ("hours", "SUM(`hours`)")],
                        aggregate=True,
                    )
                ],
                "spec": {
                    "version": 3,
                    "widgetType": "bar",
                    "encodings": {
                        "x": {
                            "fieldName": "hours",
                            "displayName": "Horas",
                            "scale": {"type": "quantitative"},
                            "format": number(1),
                        },
                        "y": {
                            "fieldName": "game_title",
                            "displayName": "Jogo",
                            "scale": {"type": "categorical", "sort": {"by": "value"}},
                        },
                    },
                    "frame": {
                        "showTitle": True,
                        "title": "Até 15 jogos com mais horas registradas",
                    },
                },
            },
            0,
            4,
            12,
            6,
        ),
        table(
            "library_table",
            "library",
            [
                ("game_title", "Jogo canônico", None),
                ("purchase_label", "Compra", None),
                ("play_label", "Play", None),
                ("hours", "Horas", 1),
                ("status", "Registro na base", None),
                ("source_titles", "Títulos originais / edições", None),
            ],
            10,
            8,
        ),
        text(
            "ignored_note",
            "## Transparência: itens fora do modelo\n\n"
            "Estes registros pertencem ao histórico, mas não viram recomendações. Incluem extras "
            "e também jogos legítimos ainda sem mapeamento seguro. "
            "Horas são preservadas como contexto.",
            18,
            2,
        ),
        table(
            "ignored_table",
            "ignored",
            [
                ("source_title", "Título original", None),
                ("purchase_label", "Compra", None),
                ("play_label", "Play", None),
                ("hours", "Horas", 1),
                ("app_type", "Tipo no catálogo", None),
                ("exclusion_reason", "Motivo da exclusão", None),
            ],
            20,
            7,
        ),
    ]
    return {
        "datasets": datasets,
        "pages": [
            {
                "name": "global_filters",
                "displayName": "Filtros",
                "pageType": "PAGE_TYPE_GLOBAL_FILTERS",
                "layout": [place(user_filter, 0, 0, 4, 2)],
            },
            {
                "name": "recommendations_page",
                "displayName": "Recomendações",
                "pageType": "PAGE_TYPE_CANVAS",
                "layout": recs,
            },
            {
                "name": "library_page",
                "displayName": "Comprados e jogados",
                "pageType": "PAGE_TYPE_CANVAS",
                "layout": library,
            },
            {
                "name": "quality_page",
                "displayName": "Qualidade e operação",
                "pageType": "PAGE_TYPE_CANVAS",
                "layout": [
                    text(
                        "quality_header",
                        "# Qualidade e operação\n\n"
                        "Indicadores da publicação ativa, independentes do usuário selecionado. "
                        "Candidatos reprovados mantêm a configuração já aprovada. "
                        "Ranking e explicações são preparados antes da ativação.",
                        0,
                        2,
                    ),
                    counter(
                        "health_recs",
                        "recommendations",
                        "Recomendações publicadas",
                        0,
                        2,
                        dataset="health",
                        aggregation="MAX",
                    ),
                    counter(
                        "health_users",
                        "users",
                        "Usuários atendidos",
                        4,
                        2,
                        dataset="health",
                        aggregation="MAX",
                    ),
                    counter(
                        "health_fallback",
                        "fallback_pct",
                        "Fallback por popularidade (%)",
                        8,
                        2,
                        dataset="health",
                        aggregation="MAX",
                        places=2,
                    ),
                    table(
                        "health_release",
                        "health",
                        [
                            ("publication_id", "Publicação", None),
                            ("model_algorithm", "Modelo ativo", None),
                            ("promotion_decision", "Decisão", None),
                            ("created_at", "Preparado em (UTC)", None),
                            ("feature_snapshot_id", "Snapshot de features", None),
                        ],
                        4,
                        4,
                    ),
                    text(
                        "quality_metrics_note",
                        "## Evidência para a decisão\n\n"
                        "Delta de NDCG e limite inferior do IC de 95% comparam o candidato com "
                        "o incumbente na coorte de confirmação. A base é histórica; "
                        "a confirmação não é um teste externo nem mede satisfação futura. "
                        "Cobertura abaixo usa o batch completo. Exclusões incluem jogos "
                        "legítimos ainda sem identificação segura.",
                        8,
                        3,
                    ),
                    table(
                        "health_metrics",
                        "health",
                        [
                            ("publication_id", "Publicação", None),
                            ("ndcg_delta", "Delta NDCG do candidato", 5),
                            ("ndcg_ci_low", "Limite inferior IC 95%", 5),
                            ("coverage_pct", "Catálogo recomendado (%)", 2),
                            ("excluded_pct", "Pares de origem excluídos (%)", 2),
                            ("max_score_error", "Maior erro ao explicar o score", 9),
                        ],
                        11,
                        4,
                        title="Qualidade do candidato e integridade da saída",
                    ),
                ],
            },
        ],
    }
