# Cabide

ERP para lojas de roupa. O nome vem de `NOME_SISTEMA`; sem a variável, é Cabide.

Venda, caixa, estoque por cor e tamanho, trocas, compras e relatórios. Feito para tablet.

Python (Flask), PostgreSQL 15 ou mais novo, Alembic. Telas em HTML com pouco JavaScript.

## Rodar neste computador (Windows)

1. No PostgreSQL, crie o usuário e o banco do ERP (pelo pgAdmin ou `psql`, com uma senha sua):

   ```sql
   CREATE ROLE erp_app LOGIN PASSWORD 'troque-esta-senha';
   CREATE DATABASE erp OWNER erp_app;
   ```

2. No terminal do PyCharm, dentro da pasta do projeto:

   ```powershell
   .venv\Scripts\python -m pip install -r requirements.txt
   copy .env.example .env
   .venv\Scripts\python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Abra o `.env` e preencha:
   - `SECRET_KEY`: o código que apareceu no passo anterior
   - `DATABASE_URL`: `postgresql+psycopg://erp_app:SENHA@localhost:5432/erp`
     (se a senha tiver `@`, `:` ou `/`, use só letras e números para simplificar)

4. Crie as tabelas, o administrador e suba o sistema:

   ```powershell
   .venv\Scripts\python -m alembic upgrade head
   .venv\Scripts\python -m app.scripts.criar_admin
   .venv\Scripts\python iniciar.py
   ```

O terminal mostra dois endereços: um para este computador e outro para o tablet na mesma rede.
Se o tablet não abrir, libere a porta 8080 no Firewall do Windows. Em `http://` use só na rede da loja.

## Primeiros passos no sistema

1. **Mais › Lojas e caixas**: confira nome, CNPJ e endereço (saem no recibo).
2. **Mais › Usuários**: crie as pessoas e envie o link de senha. Defina o desconto que cada uma pode dar.
3. **Mais › Formas de pagamento**: ligue as que a loja usa e informe as taxas. O crediário vem desligado.
4. **Produtos › Cadastrar produto**: marque cores e tamanhos e informe quantas peças há de cada.
5. **Caixa › Abrir caixa** e comece a vender.

## Testes

Use um banco só para testes: o schema `erp` dele é apagado a cada rodada.

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
$env:TEST_DATABASE_URL = "postgresql://erp_app:SENHA@localhost:5432/erp_teste"
.venv\Scripts\python -m pytest
```

## Publicar no Coolify

Use o `Dockerfile` (porta 8000, checagem em `/saude`). O container aplica as migrações ao subir.

- Não precisa de volume: as fotos ficam no banco
- Variáveis: `DATABASE_URL`, `SECRET_KEY`, `ATRAS_DE_PROXY=1`, `ATRAS_DO_CLOUDFLARE=1`, `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET`
- Só na primeira vez: `ADMIN_EMAIL`, `ADMIN_SENHA` e `ADMIN_LOJA`. A senha é provisória; apague as três depois
- Regras completas em [docs/seguranca.md](docs/seguranca.md)

## Publicar no Render

O `render.yaml` cria o sistema e o banco, na mesma região. **Os dois são pagos:** confira os planos antes de confirmar.

1. Suba esta pasta para um repositório **privado** no GitHub. O `.env` fica de fora, pelo `.gitignore`.
2. No Render: **New › Blueprint** e escolha o repositório.
3. Preencha `ADMIN_EMAIL`, `ADMIN_SENHA` (10 ou mais, com letras e números) e `ADMIN_LOJA`. Deixe o Turnstile vazio ou use suas chaves.
4. Quando subir, entre, troque a senha e apague as três variáveis `ADMIN_`.
5. Entre de dois lugares diferentes e veja em **Mais › Auditoria** se os IPs aparecem diferentes. Se vier sempre o mesmo,
   os erros de senha de uma loja podem bloquear as outras: resolva isso antes de usar.

## Onde fica cada coisa

| Pasta | O que tem |
| --- | --- |
| `migrations/versions/0001_inicial.sql` | Todas as tabelas e as regras que o banco garante |
| `app/servicos/` | Regras do negócio: venda, troca, estoque, caixa, compras, relatórios |
| `app/rotas/` | O que cada tela recebe e devolve |
| `app/seguranca.py` | Login, sessão, permissões (mapa `PERMISSAO`), auditoria, cabeçalhos |
| `app/ajuda.py` | Textos da Ajuda: tutoriais, dicas e dúvidas |
| `app/templates/`, `app/static/` | Telas |

Toda rota nova precisa entrar no mapa `PERMISSAO`; sem isso ela é recusada e o teste falha.
