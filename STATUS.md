# STATUS SAFRA ALERTA 24H

- Versão: 2.1 (código), seguindo a skill V2.0 AUTOMÁTICO
- Ambiente: **local** (modo gratuito GitHub preparado, não criado). Nada em homologação nem em produção. `production_enabled=false`.
- Última atualização: 05/12/2026, 13h10 (Brasília)

## Fontes validadas ao vivo em 05/12/2026 (pelo navegador; o container não alcança gov.br)
| Fonte | URL | Resultado | Escopo |
|---|---|---|---|
| IDAP CAP | https://idapfile.mdr.gov.br/idap/api/rss/cap | 200, Atom com CAP 1.2, 35 avisos, janela de 04:19Z a 15:52Z, cerca de 6,6 MB | Geocódigo IBGE explícito; status, msgType, references; nenhum aviso de SC na janela. Caso real de vigência com ano trocado (2036) em aviso de MG |
| Inmet | https://apiprevmet3.inmet.gov.br/avisos/ativos | 200, JSON hoje/futuro, cerca de 500 KB | Campo geocodes IBGE; nenhum aviso para as 4 cidades. Sem termos de uso publicados |
| Defesa Civil SC | https://www.defesacivil.sc.gov.br/categoria/alerta/feed/ | 200, RSS WordPress, 10 itens | Municípios ou regiões em texto; vigência relativa. Último aviso 03/12 |
| IBGE | servicodados.ibge.gov.br | Códigos confirmados | 4201109, 4214300, 4200903, 4215604 |
| Cemaden | painelalertas.cemaden.gov.br | Página carrega | Sem API documentada; só link |

## Último sucesso real por fonte
Nenhum ciclo real executado pelo coletor. Só testes com fixtures.

## Próxima execução
Nenhum agendador instalado.

## Testes (local, 05/12/2026)
- `python3 -I tests/test_coletor.py`: 22 de 22 aprovados (cidade única, regional, fora do recorte e homônimo, atualização sem duplicar, cancelamento, vigência desconhecida e anômala, expiração, fuso, próximos, exercício, conteúdo malicioso, fonte fora do ar, desaparecimento do feed, todas fora, dados velhos, nenhum alerta, formato inválido, Retry-After, resposta grande, supervisor executando o coletor, trava de produção).
- `test_supervisor.py` da V2: 7 de 7 aprovados.
- Widget renderizado no Chrome headless com snapshot de teste: faixa 970×90, versão celular e central. HTML malicioso aparece como texto.
- Não executados: homologação, CMS, agendador independente, monitor externo, reversão real.

## Decisões da Karina (05/12/2026, 13h27)
1. Visual aprovado.
2. Servidor pago e subdomínio NÃO autorizados. Modo escolhido para propor: GitHub Actions (repositório público, gratuito) + GitHub Pages. Arquivos prontos em `.github/workflows/` (coleta a cada 5 min, testes, pages). Intervalo real esperado de 5 a 20 min.
3. Espaço indicado: "Feijoada". No painel é a campanha ID 9, formato Imagem, local Anúncio Pop-UP (580×400), posição 1, já FINALIZADA. Não serve para faixa 970×90. Super banner topo tem 8 campanhas todas na posição 1 (rodízio); posições 2 a 5 estão livres.

## Bloqueios
1. Autorização para criar o repositório público `safra-alerta-24h` na conta GitHub dela.
2. Definir o espaço: novo anúncio HTML no Super banner topo posição 2 (recomendado) ou reaproveitar a Feijoada como pop-up.

## URL pública
Nenhuma.

## Custo confirmado
Nenhum.

## Reversão
Ver `deploy/DEPLOY.md`.
