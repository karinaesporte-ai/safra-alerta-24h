# SAFRA ALERTA 24H

Central de alertas oficiais da Defesa Civil para Anitápolis, Rancho Queimado, Angelina e Santa Rosa de Lima (SC), feita para o Jornal da Cidade.

- `coletor.py`: lê a IDAP (CAP), o Inmet e o RSS da Defesa Civil SC, filtra por código IBGE ou nome exato do município e grava `alertas.json`. Sem IA.
- `.github/workflows/coleta.yml`: roda a coleta a cada 5 minutos no GitHub Actions e publica os dados no ramo `dados`.
- `widget/`: faixa 970×90 e central completa, publicadas no GitHub Pages.
- `tests/`: testes de aceitação (`python -I tests/test_coletor.py`).

Este sistema reproduz avisos oficiais e não substitui os canais da Defesa Civil. Emergência: 199 (Defesa Civil) e 193 (Bombeiros).
