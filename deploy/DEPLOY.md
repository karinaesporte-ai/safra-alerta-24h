# Implantação e reversão do SAFRA ALERTA 24H

Nada disto foi executado. Depende de autorização de custo, do servidor e do espaço no CMS.

## Servidor (VPS Linux no Brasil, sempre ligado)
1. Criar usuário `safra` e as pastas `/opt/safra`, `/var/lib/safra/health`, `/var/www/safra`.
2. Copiar `coletor.py`, `supervisor.py`, `config.json` para `/opt/safra` e `widget/*` para `/var/www/safra`.
3. Homologação: rodar `python3 -I /opt/safra/coletor.py --fixtures tests/fixtures ...` e depois uma coleta real única com `production_enabled=true` e `supervisor.py --once`. Conferir `alertas.json`, tempo de resposta e tamanho baixado de cada fonte. Verificar se a IDAP responde a `If-None-Match`/`If-Modified-Since`; se não responder, avaliar intervalo maior para ela (são cerca de 6,6 MB por leitura).
4. Instalar `deploy/safra-supervisor.service` e o `Caddyfile`. `systemctl enable --now safra-supervisor`.
5. Monitor externo independente (ex.: UptimeRobot gratuito) lendo `/health.json` e `/alertas.json` a cada 5 min, com aviso por e-mail para o destinatário autorizado.
6. Prova de autonomia: deixar 24 h rodando com Claude e computador fechados e conferir `health.json`, `journalctl -u safra-supervisor` e o histórico no banco.

## CMS
1. Num espaço de teste livre, colar primeiro um HTML estático inofensivo; depois o `incorporar-no-cms.html` com a URL real.
2. Conferir desktop e celular, e que as campanhas atuais seguem iguais.
3. Se o CMS bloquear iframe, usar link para `central.html` sem contornar o bloqueio.

## Reversão
- Widget: desativar apenas o anúncio novo no CMS.
- Serviço: `systemctl disable --now safra-supervisor`. O arquivo `alertas.json` envelhece e a faixa passa sozinha a mostrar "Atualização indisponível" com o link oficial.
- Dados: o banco `/var/lib/safra/safra.db` fica guardado para auditoria.
