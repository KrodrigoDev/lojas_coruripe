-- ERP Lojas Coruripe: estrutura inicial (PostgreSQL 15 ou mais novo).
-- Aplicada pela migração 0001. Não edite depois de usada: crie outra migração.
-- Horários sempre em timestamptz; a tela converte para o fuso da loja.

SET LOCAL search_path = erp;

-- 1. LOJAS E ACESSO ---------------------------------------------------------
CREATE TABLE loja (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome         text NOT NULL UNIQUE,
  cnpj         text UNIQUE,
  ie           text,
  endereco     text,
  telefone     text,
  fuso         text NOT NULL DEFAULT 'America/Maceio',
  comissao_pct numeric(5,2) NOT NULL DEFAULT 0 CHECK (comissao_pct BETWEEN 0 AND 100),
  ativa        boolean NOT NULL DEFAULT true
);

CREATE TABLE usuario (
  id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome                text NOT NULL,
  email               text NOT NULL UNIQUE CHECK (email = lower(btrim(email))),
  senha_hash          text,
  perfil              text NOT NULL CHECK (perfil IN ('admin','gerente','vendedor')),
  desconto_max_pct    numeric(5,2) NOT NULL DEFAULT 0 CHECK (desconto_max_pct BETWEEN 0 AND 100),
  sessao_versao       integer NOT NULL DEFAULT 1,
  trocar_senha        boolean NOT NULL DEFAULT true,
  ativo               boolean NOT NULL DEFAULT true,
  criado_em           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE usuario_loja (
  usuario_id bigint NOT NULL REFERENCES usuario,
  loja_id    bigint NOT NULL REFERENCES loja,
  PRIMARY KEY (usuario_id, loja_id)
);

CREATE TABLE token_acesso (            -- convite e redefinição de senha
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  usuario_id bigint NOT NULL REFERENCES usuario,
  tipo       text NOT NULL CHECK (tipo IN ('convite','redefinicao')),
  token_hash text NOT NULL UNIQUE,     -- nunca o token em si
  expira_em  timestamptz NOT NULL,
  usado_em   timestamptz
);

CREATE TABLE auditoria (               -- só inserção
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  quando      timestamptz NOT NULL DEFAULT now(),
  usuario_id  bigint REFERENCES usuario,
  loja_id     bigint REFERENCES loja,
  login       text,
  ip          inet,
  acao        text NOT NULL,
  entidade    text,
  entidade_id bigint,
  detalhe     jsonb
);
CREATE INDEX ON auditoria (acao, quando);

CREATE TABLE numerador (               -- numeração por loja e tipo de documento
  loja_id bigint NOT NULL REFERENCES loja,
  tipo    text NOT NULL,
  ultimo  bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (loja_id, tipo)
);

-- 2. CATÁLOGO ---------------------------------------------------------------
CREATE TABLE categoria (               -- pai_id vazio = categoria; preenchido = subcategoria
  id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  pai_id bigint REFERENCES categoria,
  nome   text NOT NULL,
  UNIQUE NULLS NOT DISTINCT (pai_id, nome)
);
CREATE TABLE marca (
  id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome text NOT NULL UNIQUE
);
CREATE TABLE cor (
  id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome text NOT NULL UNIQUE,
  hex  text CHECK (hex ~ '^#[0-9A-Fa-f]{6}$')
);
CREATE TABLE tamanho (
  id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  grade text NOT NULL,                 -- Letras, Numérica, Infantil, Calçado
  nome  text NOT NULL,                 -- P, M, G / 38, 40, 42
  ordem integer NOT NULL,
  UNIQUE (grade, nome)
);
CREATE TABLE fornecedor (
  id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome     text NOT NULL,
  cnpj_cpf text UNIQUE,
  telefone text,
  email    text,
  ativo    boolean NOT NULL DEFAULT true
);

CREATE TABLE produto (                 -- o modelo da peça
  id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  codigo            text NOT NULL UNIQUE,
  nome              text NOT NULL,
  descricao         text,
  categoria_id      bigint REFERENCES categoria,
  marca_id          bigint REFERENCES marca,
  preco_venda       numeric(12,2) NOT NULL CHECK (preco_venda >= 0),
  preco_promocional numeric(12,2) CHECK (preco_promocional >= 0),
  promo_inicio      date,
  promo_fim         date,
  comissao_pct      numeric(5,2) CHECK (comissao_pct BETWEEN 0 AND 100), -- vazio = padrão da loja
  ncm               text,              -- reservado para a nota fiscal
  ativo             boolean NOT NULL DEFAULT true,
  criado_em         timestamptz NOT NULL DEFAULT now(),
  CHECK (promo_fim >= promo_inicio)
);

CREATE TABLE produto_variacao (        -- a peça vendida: modelo + cor + tamanho
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  produto_id  bigint NOT NULL REFERENCES produto,
  cor_id      bigint REFERENCES cor,
  tamanho_id  bigint REFERENCES tamanho,
  sku         text NOT NULL UNIQUE,    -- vai na etiqueta
  ean         text UNIQUE,             -- código do fabricante, se houver
  preco_venda numeric(12,2) CHECK (preco_venda >= 0), -- vazio = preço do produto
  custo_medio numeric(12,4) NOT NULL DEFAULT 0 CHECK (custo_medio >= 0),
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE NULLS NOT DISTINCT (produto_id, cor_id, tamanho_id)
);

CREATE TABLE produto_foto (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  produto_id bigint NOT NULL REFERENCES produto,
  cor_id     bigint REFERENCES cor,
  arquivo    text NOT NULL,
  ordem      integer NOT NULL DEFAULT 1
);

CREATE TABLE produto_fornecedor (
  produto_id    bigint NOT NULL REFERENCES produto,
  fornecedor_id bigint NOT NULL REFERENCES fornecedor,
  codigo_ref    text,
  principal     boolean NOT NULL DEFAULT false,
  PRIMARY KEY (produto_id, fornecedor_id)
);
CREATE UNIQUE INDEX um_fornecedor_principal ON produto_fornecedor (produto_id) WHERE principal;

-- 3. CLIENTES ---------------------------------------------------------------
CREATE TABLE cliente (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome           text NOT NULL,
  celular        text,
  email          text,
  cpf_cnpj       text UNIQUE,
  nascimento     date,
  observacao     text,
  limite_crediario numeric(12,2) NOT NULL DEFAULT 0 CHECK (limite_crediario >= 0),
  aceita_contato boolean NOT NULL DEFAULT false,
  ativo          boolean NOT NULL DEFAULT true,
  criado_em      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON cliente (celular);

CREATE TABLE cliente_endereco (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  cliente_id  bigint NOT NULL REFERENCES cliente,
  logradouro  text NOT NULL,
  numero      text,
  complemento text,
  bairro      text,
  cidade      text,
  uf          char(2),
  cep         text,
  principal   boolean NOT NULL DEFAULT true
);

-- 4. CAIXA ------------------------------------------------------------------
CREATE TABLE caixa (
  id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  loja_id bigint NOT NULL REFERENCES loja,
  nome    text NOT NULL,
  UNIQUE (loja_id, nome)
);
CREATE TABLE caixa_sessao (            -- da abertura ao fechamento
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  caixa_id       bigint NOT NULL REFERENCES caixa,
  aberto_por     bigint NOT NULL REFERENCES usuario,
  aberto_em      timestamptz NOT NULL DEFAULT now(),
  valor_abertura numeric(12,2) NOT NULL DEFAULT 0 CHECK (valor_abertura >= 0),
  fechado_por    bigint REFERENCES usuario,
  fechado_em     timestamptz,
  valor_esperado numeric(12,2),
  valor_contado  numeric(12,2),
  diferenca      numeric(12,2) GENERATED ALWAYS AS (valor_contado - valor_esperado) STORED,
  CHECK ((fechado_em IS NULL) = (valor_contado IS NULL))
);
CREATE UNIQUE INDEX uma_sessao_aberta ON caixa_sessao (caixa_id) WHERE fechado_em IS NULL;

CREATE TABLE caixa_movimento (         -- dinheiro que entra ou sai sem ser venda
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  sessao_id  bigint NOT NULL REFERENCES caixa_sessao,
  tipo       text NOT NULL CHECK (tipo IN ('suprimento','sangria','despesa','estorno')),
  valor      numeric(12,2) NOT NULL CHECK (valor > 0),
  motivo     text NOT NULL,
  usuario_id bigint NOT NULL REFERENCES usuario,
  criado_em  timestamptz NOT NULL DEFAULT now()
);

-- 5. VENDAS, PEDIDOS E ORÇAMENTOS -------------------------------------------
CREATE TABLE venda (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  loja_id         bigint NOT NULL REFERENCES loja,
  tipo            text NOT NULL CHECK (tipo IN ('orcamento','pedido','venda')),
  numero          bigint NOT NULL,
  situacao        text NOT NULL DEFAULT 'aberta' CHECK (situacao IN ('aberta','concluida','cancelada')),
  origem_id       bigint REFERENCES venda,   -- o orçamento ou pedido que virou esta venda
  cliente_id      bigint REFERENCES cliente, -- vazio = cliente avulso
  vendedor_id     bigint NOT NULL REFERENCES usuario,
  criado_por      bigint NOT NULL REFERENCES usuario,
  caixa_sessao_id bigint REFERENCES caixa_sessao,
  validade        date,
  subtotal        numeric(12,2) NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
  desconto        numeric(12,2) NOT NULL DEFAULT 0 CHECK (desconto >= 0),
  taxa_entrega    numeric(12,2) NOT NULL DEFAULT 0 CHECK (taxa_entrega >= 0),
  total           numeric(12,2) GENERATED ALWAYS AS (subtotal - desconto + taxa_entrega) STORED,
  desconto_autorizado_por bigint REFERENCES usuario, -- gerente que liberou acima do limite
  observacao      text,
  chave_unica     uuid NOT NULL UNIQUE,      -- criada no tablet; impede venda em dobro
  criado_em       timestamptz NOT NULL DEFAULT now(),
  concluida_em    timestamptz,
  cancelada_em    timestamptz,
  cancelada_por   bigint REFERENCES usuario,
  motivo_cancelamento text,
  UNIQUE (loja_id, tipo, numero),
  CHECK (desconto <= subtotal),
  CHECK (tipo <> 'orcamento' OR cliente_id IS NOT NULL),
  CHECK (tipo <> 'venda' OR situacao <> 'concluida' OR (caixa_sessao_id IS NOT NULL AND concluida_em IS NOT NULL)),
  CHECK ((situacao = 'cancelada') = (cancelada_em IS NOT NULL AND cancelada_por IS NOT NULL AND motivo_cancelamento IS NOT NULL))
);
CREATE INDEX ON venda (loja_id, concluida_em);
CREATE INDEX ON venda (cliente_id);

CREATE TABLE venda_item (              -- guarda a foto do momento: preço, custo e comissão
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  venda_id       bigint NOT NULL REFERENCES venda,
  variacao_id    bigint NOT NULL REFERENCES produto_variacao,
  descricao      text NOT NULL,
  quantidade     integer NOT NULL CHECK (quantidade > 0),
  preco_unitario numeric(12,2) NOT NULL CHECK (preco_unitario >= 0),
  desconto       numeric(12,2) NOT NULL DEFAULT 0 CHECK (desconto >= 0),
  total          numeric(12,2) GENERATED ALWAYS AS (quantidade * preco_unitario - desconto) STORED,
  custo_unitario numeric(12,4) NOT NULL DEFAULT 0,
  comissao_pct   numeric(5,2) NOT NULL DEFAULT 0,
  observacao     text,
  CHECK (desconto <= quantidade * preco_unitario)
);
CREATE INDEX ON venda_item (venda_id);
CREATE INDEX ON venda_item (variacao_id);

CREATE TABLE entrega (
  venda_id     bigint PRIMARY KEY REFERENCES venda,
  endereco     text NOT NULL,
  entregador   text,
  situacao     text NOT NULL DEFAULT 'a_entregar' CHECK (situacao IN ('a_entregar','em_rota','entregue')),
  entregue_em  timestamptz
);

CREATE TABLE forma_pagamento (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome         text NOT NULL UNIQUE,
  tipo         text NOT NULL CHECK (tipo IN ('dinheiro','credito','debito','pix','cheque','crediario','credito_loja','outro')),
  max_parcelas integer NOT NULL DEFAULT 1 CHECK (max_parcelas >= 1),
  taxa_pct     numeric(5,2) NOT NULL DEFAULT 0,   -- taxa da maquininha
  ativa        boolean NOT NULL DEFAULT true
);

CREATE TABLE venda_pagamento (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  venda_id   bigint NOT NULL REFERENCES venda,
  forma_id   bigint NOT NULL REFERENCES forma_pagamento,
  valor      numeric(12,2) NOT NULL CHECK (valor > 0),   -- quanto abate da venda
  recebido   numeric(12,2) NOT NULL,                     -- quanto o cliente entregou
  troco      numeric(12,2) GENERATED ALWAYS AS (recebido - valor) STORED,
  parcelas   integer NOT NULL DEFAULT 1 CHECK (parcelas >= 1),
  taxa_valor numeric(12,2) NOT NULL DEFAULT 0,
  CHECK (recebido >= valor)
);
CREATE INDEX ON venda_pagamento (venda_id);

-- 6. TROCAS E DEVOLUÇÕES ----------------------------------------------------
CREATE TABLE devolucao (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  loja_id     bigint NOT NULL REFERENCES loja,     -- pode ser outra loja
  numero      bigint NOT NULL,
  venda_id    bigint NOT NULL REFERENCES venda,
  cliente_id  bigint REFERENCES cliente,
  destino     text NOT NULL CHECK (destino IN ('credito_loja','reembolso')),
  forma_id    bigint REFERENCES forma_pagamento,   -- como o reembolso foi pago
  motivo      text NOT NULL,
  usuario_id  bigint NOT NULL REFERENCES usuario,
  chave_unica uuid NOT NULL UNIQUE,
  criado_em   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (loja_id, numero),
  CHECK (destino <> 'credito_loja' OR cliente_id IS NOT NULL),
  CHECK (destino <> 'reembolso' OR forma_id IS NOT NULL)
);
CREATE TABLE devolucao_item (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  devolucao_id  bigint NOT NULL REFERENCES devolucao,
  venda_item_id bigint NOT NULL REFERENCES venda_item,
  quantidade    integer NOT NULL CHECK (quantidade > 0),
  valor         numeric(12,2) NOT NULL CHECK (valor >= 0),
  volta_estoque boolean NOT NULL DEFAULT true      -- falso = peça com defeito
);
CREATE TABLE credito_cliente_movimento (           -- vale-troca: saldo = soma
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  cliente_id   bigint NOT NULL REFERENCES cliente,
  valor        numeric(12,2) NOT NULL CHECK (valor <> 0), -- + entra, - usa
  devolucao_id bigint REFERENCES devolucao,
  venda_id     bigint REFERENCES venda,
  usuario_id   bigint NOT NULL REFERENCES usuario,
  criado_em    timestamptz NOT NULL DEFAULT now()
);

-- 7. COMPRAS E TRANSFERÊNCIAS -----------------------------------------------
CREATE TABLE compra (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  loja_id       bigint NOT NULL REFERENCES loja,
  fornecedor_id bigint NOT NULL REFERENCES fornecedor,
  nota          text,
  situacao      text NOT NULL DEFAULT 'rascunho' CHECK (situacao IN ('rascunho','recebida','cancelada')),
  frete         numeric(12,2) NOT NULL DEFAULT 0,
  desconto      numeric(12,2) NOT NULL DEFAULT 0,
  usuario_id    bigint NOT NULL REFERENCES usuario,
  criado_em     timestamptz NOT NULL DEFAULT now(),
  recebida_em   timestamptz
);
CREATE TABLE compra_item (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  compra_id      bigint NOT NULL REFERENCES compra,
  variacao_id    bigint NOT NULL REFERENCES produto_variacao,
  quantidade     integer NOT NULL CHECK (quantidade > 0),
  custo_unitario numeric(12,4) NOT NULL CHECK (custo_unitario >= 0),
  UNIQUE (compra_id, variacao_id)
);
CREATE TABLE transferencia (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  loja_origem_id  bigint NOT NULL REFERENCES loja,
  loja_destino_id bigint NOT NULL REFERENCES loja,
  situacao        text NOT NULL DEFAULT 'enviada' CHECK (situacao IN ('enviada','recebida','cancelada')),
  enviada_por     bigint NOT NULL REFERENCES usuario,
  enviada_em      timestamptz NOT NULL DEFAULT now(),
  recebida_por    bigint REFERENCES usuario,
  recebida_em     timestamptz,
  CHECK (loja_origem_id <> loja_destino_id)
);
CREATE TABLE transferencia_item (
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  transferencia_id bigint NOT NULL REFERENCES transferencia,
  variacao_id      bigint NOT NULL REFERENCES produto_variacao,
  quantidade       integer NOT NULL CHECK (quantidade > 0),
  UNIQUE (transferencia_id, variacao_id)
);

-- 8. ESTOQUE ----------------------------------------------------------------
CREATE TABLE estoque_saldo (           -- quanto há agora; só o gatilho escreve quantidade
  loja_id     bigint NOT NULL REFERENCES loja,
  variacao_id bigint NOT NULL REFERENCES produto_variacao,
  quantidade  integer NOT NULL DEFAULT 0 CONSTRAINT estoque_nao_negativo CHECK (quantidade >= 0),
  reservado   integer NOT NULL DEFAULT 0 CHECK (reservado >= 0),   -- pedidos em aberto
  disponivel  integer GENERATED ALWAYS AS (quantidade - reservado) STORED,
  minimo      integer,
  maximo      integer,
  PRIMARY KEY (loja_id, variacao_id),
  CHECK (maximo >= minimo),
  CONSTRAINT reserva_respeitada CHECK (reservado <= quantidade)  -- não vende peça separada para pedido
);

CREATE TABLE estoque_movimento (       -- o extrato: toda entrada e saída, nunca editado
  id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  loja_id               bigint NOT NULL REFERENCES loja,
  variacao_id           bigint NOT NULL REFERENCES produto_variacao,
  tipo                  text NOT NULL CHECK (tipo IN ('inicial','compra','venda','cancelamento','devolucao',
                                                      'ajuste','perda','transferencia_saida','transferencia_entrada')),
  quantidade            integer NOT NULL CHECK (quantidade <> 0),  -- + entra, - sai
  saldo_apos            integer NOT NULL,
  custo_unitario        numeric(12,4),
  venda_item_id         bigint REFERENCES venda_item,
  devolucao_item_id     bigint REFERENCES devolucao_item,
  compra_item_id        bigint REFERENCES compra_item,
  transferencia_item_id bigint REFERENCES transferencia_item,
  motivo                text,
  usuario_id            bigint NOT NULL REFERENCES usuario,
  criado_em             timestamptz NOT NULL DEFAULT now(),
  CHECK (tipo NOT IN ('ajuste','perda') OR motivo IS NOT NULL),
  CHECK (tipo NOT IN ('inicial','compra') OR custo_unitario IS NOT NULL)
);
CREATE INDEX ON estoque_movimento (variacao_id, loja_id, criado_em);

-- 9. FINANCEIRO -------------------------------------------------------------
CREATE TABLE conta_receber (           -- parcelas do crediário
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  venda_id   bigint NOT NULL REFERENCES venda,
  cliente_id bigint NOT NULL REFERENCES cliente,
  parcela    integer NOT NULL,
  vencimento date NOT NULL,
  valor      numeric(12,2) NOT NULL CHECK (valor > 0),
  abatido    numeric(12,2) NOT NULL DEFAULT 0 CHECK (abatido >= 0), -- devolução que reduziu a dívida
  cancelada  boolean NOT NULL DEFAULT false,
  UNIQUE (venda_id, parcela)
);
CREATE TABLE recebimento (             -- cada pagamento de parcela, inclusive parcial
  id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  conta_receber_id bigint NOT NULL REFERENCES conta_receber,
  forma_id         bigint NOT NULL REFERENCES forma_pagamento,
  caixa_sessao_id  bigint NOT NULL REFERENCES caixa_sessao,
  valor            numeric(12,2) NOT NULL CHECK (valor > 0),
  juros            numeric(12,2) NOT NULL DEFAULT 0,
  usuario_id       bigint NOT NULL REFERENCES usuario,
  chave_unica      uuid NOT NULL UNIQUE,
  criado_em        timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE despesa_categoria (
  id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nome text NOT NULL UNIQUE
);
CREATE TABLE conta_pagar (
  id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  loja_id              bigint NOT NULL REFERENCES loja,
  despesa_categoria_id bigint REFERENCES despesa_categoria,
  fornecedor_id        bigint REFERENCES fornecedor,
  compra_id            bigint REFERENCES compra,
  descricao            text NOT NULL,
  vencimento           date NOT NULL,
  valor                numeric(12,2) NOT NULL CHECK (valor > 0),
  pago_em              date,
  valor_pago           numeric(12,2),
  forma_id             bigint REFERENCES forma_pagamento,
  usuario_id           bigint NOT NULL REFERENCES usuario,
  CHECK ((pago_em IS NULL) = (valor_pago IS NULL))
);

-- 10. REGRAS QUE O BANCO GARANTE --------------------------------------------
-- Próximo número por loja e tipo, sem repetir mesmo com dois tablets ao mesmo tempo.
CREATE FUNCTION proximo_numero(p_loja bigint, p_tipo text) RETURNS bigint LANGUAGE sql
SET search_path = erp AS $$
  INSERT INTO numerador AS n (loja_id, tipo, ultimo) VALUES (p_loja, p_tipo, 1)
  ON CONFLICT (loja_id, tipo) DO UPDATE SET ultimo = n.ultimo + 1
  RETURNING ultimo
$$;

-- Todo movimento atualiza o saldo; entrada com custo refaz o custo médio.
CREATE FUNCTION aplicar_movimento() RETURNS trigger LANGUAGE plpgsql
SET search_path = erp AS $$
DECLARE total_antes integer;
BEGIN
  IF NEW.tipo IN ('inicial','compra') THEN
    PERFORM 1 FROM produto_variacao WHERE id = NEW.variacao_id FOR UPDATE;
    SELECT coalesce(sum(quantidade),0) INTO total_antes FROM estoque_saldo WHERE variacao_id = NEW.variacao_id;
    UPDATE produto_variacao
       SET custo_medio = (total_antes * custo_medio + NEW.quantidade * NEW.custo_unitario) / (total_antes + NEW.quantidade)
     WHERE id = NEW.variacao_id;
  END IF;
  INSERT INTO estoque_saldo (loja_id, variacao_id) VALUES (NEW.loja_id, NEW.variacao_id) ON CONFLICT DO NOTHING;
  UPDATE estoque_saldo SET quantidade = quantidade + NEW.quantidade
   WHERE loja_id = NEW.loja_id AND variacao_id = NEW.variacao_id
  RETURNING quantidade INTO NEW.saldo_apos;
  RETURN NEW;
END $$;
CREATE TRIGGER aplicar_movimento BEFORE INSERT ON estoque_movimento
  FOR EACH ROW EXECUTE FUNCTION aplicar_movimento();

-- Extrato e auditoria não se editam nem se apagam: corrige-se com outro lançamento.
CREATE FUNCTION so_insercao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% aceita só inclusão', TG_TABLE_NAME; END $$;
CREATE TRIGGER so_insercao BEFORE UPDATE OR DELETE ON estoque_movimento
  FOR EACH ROW EXECUTE FUNCTION so_insercao();
CREATE TRIGGER so_insercao BEFORE UPDATE OR DELETE ON auditoria
  FOR EACH ROW EXECUTE FUNCTION so_insercao();
CREATE TRIGGER so_insercao BEFORE UPDATE OR DELETE ON credito_cliente_movimento
  FOR EACH ROW EXECUTE FUNCTION so_insercao();

-- Só dinheiro dá troco.
CREATE FUNCTION conferir_troco() RETURNS trigger LANGUAGE plpgsql
SET search_path = erp AS $$
BEGIN
  IF NEW.recebido > NEW.valor AND (SELECT tipo FROM forma_pagamento WHERE id = NEW.forma_id) <> 'dinheiro' THEN
    RAISE EXCEPTION 'só dinheiro aceita valor maior que o total a receber';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER conferir_troco BEFORE INSERT OR UPDATE ON venda_pagamento
  FOR EACH ROW EXECUTE FUNCTION conferir_troco();

-- Venda concluída fecha a conta: itens = subtotal e pagamentos = total (conferido no fim da transação).
CREATE FUNCTION conferir_venda() RETURNS trigger LANGUAGE plpgsql
SET search_path = erp AS $$
DECLARE v venda; itens numeric; pagos numeric;
BEGIN
  SELECT * INTO v FROM venda WHERE id = NEW.id;
  IF v.tipo = 'venda' AND v.situacao = 'concluida' THEN
    SELECT coalesce(sum(total),0) INTO itens FROM venda_item WHERE venda_id = v.id;
    SELECT coalesce(sum(valor),0) INTO pagos FROM venda_pagamento WHERE venda_id = v.id;
    IF itens <> v.subtotal THEN RAISE EXCEPTION 'subtotal % diferente dos itens %', v.subtotal, itens; END IF;
    IF pagos <> v.total THEN RAISE EXCEPTION 'pagamentos % diferentes do total %', pagos, v.total; END IF;
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER conferir_venda AFTER INSERT OR UPDATE ON venda
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION conferir_venda();

-- Venda concluída não muda: corrige-se cancelando ou devolvendo.
CREATE FUNCTION travar_venda_fechada() RETURNS trigger LANGUAGE plpgsql
SET search_path = erp AS $$
BEGIN
  IF (SELECT situacao FROM venda WHERE id = coalesce(NEW.venda_id, OLD.venda_id) FOR UPDATE) <> 'aberta' THEN
    RAISE EXCEPTION 'venda fechada não pode ser alterada';
  END IF;
  RETURN coalesce(NEW, OLD);
END $$;
CREATE TRIGGER travar BEFORE INSERT OR UPDATE OR DELETE ON venda_item
  FOR EACH ROW EXECUTE FUNCTION travar_venda_fechada();
CREATE TRIGGER travar BEFORE INSERT OR UPDATE OR DELETE ON venda_pagamento
  FOR EACH ROW EXECUTE FUNCTION travar_venda_fechada();

-- Não se devolve mais peças do que foram vendidas.
CREATE FUNCTION conferir_devolucao() RETURNS trigger LANGUAGE plpgsql
SET search_path = erp AS $$
DECLARE vendida integer; ja integer;
BEGIN
  SELECT quantidade INTO vendida FROM venda_item WHERE id = NEW.venda_item_id FOR UPDATE;
  SELECT coalesce(sum(quantidade),0) INTO ja FROM devolucao_item WHERE venda_item_id = NEW.venda_item_id;
  IF ja + NEW.quantidade > vendida THEN
    RAISE EXCEPTION 'devolução maior que a quantidade vendida';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER conferir_devolucao BEFORE INSERT ON devolucao_item
  FOR EACH ROW EXECUTE FUNCTION conferir_devolucao();

-- Busca sem diferenciar acento nem maiúscula.
CREATE FUNCTION sem_acento(t text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT translate(lower(coalesce(t,'')), 'áàâãäéèêëíìîïóòôõöúùûüçñ', 'aaaaaeeeeiiiiooooouuuucn')
$$;

-- 11. DADOS INICIAIS --------------------------------------------------------
INSERT INTO forma_pagamento (nome, tipo, max_parcelas, ativa) VALUES
  ('Dinheiro','dinheiro',1,true), ('Pix','pix',1,true), ('Cartão de Débito','debito',1,true),
  ('Cartão de Crédito','credito',12,true), ('Cheque','cheque',1,false), ('Vale-troca','credito_loja',1,true),
  ('Crediário','crediario',10,false), ('Outros meios','outro',1,false);
INSERT INTO tamanho (grade, nome, ordem) VALUES
  ('Letras','PP',1),('Letras','P',2),('Letras','M',3),('Letras','G',4),('Letras','GG',5),('Letras','XG',6);
INSERT INTO tamanho (grade, nome, ordem) SELECT 'Numérica', n::text, n FROM generate_series(34,56,2) n;
INSERT INTO tamanho (grade, nome, ordem) SELECT 'Infantil', n::text, n FROM unnest(ARRAY[1,2,3,4,6,8,10,12,14,16]) n;
INSERT INTO tamanho (grade, nome, ordem) VALUES ('Único','Único',1);
INSERT INTO cor (nome, hex) VALUES ('Preto','#1A1A1A'),('Branco','#FFFFFF'),('Cinza','#8A8F98'),('Azul','#2B5FC7'),
  ('Vermelho','#C62828'),('Verde','#2E7D32'),('Amarelo','#F2C230'),('Rosa','#E58AAE'),('Bege','#D9C3A0'),('Marrom','#6B4A2F');
INSERT INTO despesa_categoria (nome) VALUES ('Aluguel'),('Energia'),('Internet e telefone'),('Salários'),('Fornecedor'),('Impostos'),('Outros');
