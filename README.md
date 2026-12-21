# BrasilAoVivo M3U (SS IPTV)

Gera e mantém uma lista **M3U** otimizada para **SS IPTV** a partir do catálogo de [brasilaovivo.tv](https://brasilaovivo.tv/).

## Funcionalidades

- Coleta **todos os canais** listados no site (payload SSR Nuxt + links)
- Categorias via `group-title` (padrão: **Geral**, como no site)
- Nomes e logos quando disponíveis
- Atualização a cada **6 horas** (GitHub Actions)
- **Canais ativos** permanecem na lista
- Canais que falham no check são removidos **somente após 6 atualizações** consecutivas sem sucesso
- Novos canais encontrados são acrescentados automaticamente
- Formato M3U compatível com SS IPTV (`tvg-name`, `tvg-logo`, `group-title`)

## Arquivos gerados

| Arquivo | Descrição |
|---------|-----------|
| `data/brasilaovivo.m3u` | Lista completa (catálogo brasilaovivo + streams públicos casados por nome) |
| `data/brasilaovivo_verified.m3u` | Somente streams que passaram no check ao vivo |
| `data/brasilaovivo_with_inactive.m3u` | Inclui entradas ainda no período de graça |
| `data/channels_state.json` | Estado persistente (histórico de inatividade) |

## Uso no SS IPTV

1. Publique este repositório no GitHub (público).
2. Após o workflow rodar, use a URL raw da lista, por exemplo:

```text
https://raw.githubusercontent.com/<SEU_USUARIO>/<REPO>/main/data/brasilaovivo.m3u
```

3. No SS IPTV: **Lista de canais → Adicionar lista → URL**.

## Executar localmente

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Testes
python -m unittest discover -s tests -v

# Atualização completa (scrape + validação de streams)
python src/update.py

# Só catálogo (rápido)
python src/update.py --skip-stream-check

# Teste com poucos canais
python src/update.py --max-channels 15
```

## Limitações importantes

O site **brasilaovivo.tv** é uma plataforma white-label (LimeHD / TechnetTV). Muitos streams na web:

- Exigem app oficial / fingerprint de dispositivo
- Redirecionam para um **placeholder** (banner) em vez do sinal ao vivo
- Podem estar geo-bloqueados ou indisponíveis no momento do check

O validador **rejeita** playlists claramente identificadas como banner (`banner_update`, fingerprint de baixa taxa de quadros). Por isso, em ambientes sem o app, a quantidade de streams “OK” pode ser baixa mesmo com dezenas de canais no catálogo.

Para uma lista mais estável de canais abertos brasileiros, considere complementar com fontes públicas (ex.: [iptv-org Brazil](https://iptv-org.github.io/iptv/countries/br.m3u)).

## Estrutura

```text
├── src/
│   ├── scraper.py         # Coleta + validação de streams
│   ├── m3u_generator.py   # Geração M3U (SS IPTV)
│   └── update.py          # Orquestra scrape → merge → gravação
├── data/                  # Saídas (commitadas pelo CI)
├── tests/
├── .github/workflows/update-playlist.yml
├── requirements.txt
└── README.md
```

## Política de inatividade

1. Canal **ativo** nesta rodada → `inactive_count = 0`, entra na M3U.
2. Canal **inativo** mas já conhecido → `inactive_count += 1`; permanece na lista se `inactive_count < 6` e ainda houver URL anterior.
3. Após **6** falhas seguidas → removido.
4. Canal **novo** e já inativo → só entra quando passar a responder.

## Licença

Uso educacional / pessoal. Respeite os termos do site de origem e a legislação local sobre retransmissão.
