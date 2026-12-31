# Segurança

Segue o padrão usado nos outros sistemas, adaptado para a loja. Quem protege é o servidor, em cada ação.

## O que o sistema faz

- **Login** por e-mail e senha. 5 erros no mesmo e-mail ou 30 no mesmo IP, em 15 minutos, bloqueiam. A contagem vem da auditoria.
- **Senha**: hash do Werkzeug, mínimo de 10 caracteres com letras e números. Convite e redefinição por link de uso único, com 2 dias de validade; no banco fica só o hash do link.
- **Sessão** de 12 horas, conferida no banco a cada tela. Sair, trocar a senha, mudar de perfil ou ser desativado derruba todos os aparelhos.
- **Permissão** num mapa único (`PERMISSAO`, em `app/seguranca.py`), por perfil e por loja. Rota fora do mapa é recusada. Toda recusa vai para a auditoria.
- **Desconto** acima do limite da pessoa exige a senha de um gerente na hora, e fica registrado quem autorizou.
- **Preço e custo** vêm sempre do banco, nunca do tablet.
- **Origem**: gravação só é aceita quando vem do próprio sistema.
- **Cabeçalhos**: CSP sem `unsafe-inline`; fontes, ícones e scripts são do próprio sistema. Câmera bloqueada.
- **Fotos** conferidas pelo conteúdo, regravadas em WebP, sem os dados do arquivo original, e servidas só para quem está logado.
- **Planilhas** com proteção contra fórmula.
- **Auditoria** só de inserção: logins, recusas, descontos, cancelamentos, ajustes, caixa, preços, usuários e exportações.
- **Cartão**: o sistema guarda só a forma, o valor e as parcelas.
- **Administrador principal**: um só, o primeiro criado. Só ele gera mensalidade, muda a chave Pix e bloqueia loja, e outro administrador não altera nem gera senha para ele. Para trocar: `python -m app.scripts.admin_principal pessoa@email.com`.
- **Loja bloqueada**: a recusa é no servidor, em toda tela e na API, inclusive para sessões já abertas.
- **Caixa apagado**: some das telas, mas a linha, o motivo e quem apagou ficam no banco e na auditoria.

## O que depende de quem publica

- [ ] `SECRET_KEY` própria e `.env` fora do Git
- [ ] Usuário de banco próprio, dono do schema `erp`
- [ ] Cloudflare com proxy ligado, SSL Full (strict) e a origem fechada para os IPs dela
- [ ] `ATRAS_DE_PROXY=1` e `ATRAS_DO_CLOUDFLARE=1`. **Só ligue a segunda atrás da Cloudflare**: fora dela o cabeçalho pode ser forjado
- [ ] Turnstile com as duas variáveis preenchidas
- [ ] `ALERTA_EMAIL` e `SMTP_*`, para receber aviso de login bloqueado
- [ ] Backup diário do banco (as fotos estão nele), para fora do servidor, com teste de restauração

## Incidente

1. Conter: `python -m app.scripts.encerrar_sessoes pessoa@loja.com --desativar` ou `--todos`.
2. Trocar o que pode ter vazado: `SECRET_KEY` (derruba todas as sessões) e a senha do usuário do banco.
3. Investigar em **Mais › Auditoria** e nos logs.
4. Se houve dado pessoal exposto, avaliar com o jurídico a comunicação exigida pela LGPD.
