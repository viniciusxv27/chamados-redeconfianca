import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Alternar, AvisoErro, Folha } from '@/components/chamados/folha';
import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { CampoDataExtra, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { BuscaProduto } from '@/components/modulos/vendas/lancar/busca-produto';
import { Bloco, CaixaErros, CampoDinheiro } from '@/components/modulos/vendas/lancar/pecas';
import { Botao, Campo, Cartao, Texto } from '@/components/ui';
import { useEditarVenda, useExcluirVenda, useFormularioEdicao } from '@/hooks/modulos/vendas_gestao';
import { mensagemDoErro } from '@/services/api';
import type { ProdutoVenda } from '@/services/modulos/vendas';
import type { FormularioEdicao } from '@/services/modulos/vendas_gestao';
import { reais } from '@/utils/dinheiro';

type Campos = Record<string, string | boolean>;
type Novo = { k: number; p: ProdutoVenda; serial: string; prateleira: boolean; valor: string };

const PROD = ['remover', 'nome', 'serial', 'prateleira', 'sku', 'cor', 'sugerido', 'rv', 'rv_valor', 'rv_codigo', 'ra', 'ra_valor', 'ra_pedido', 'ras', 'ras_valor', 'ras_pedido', 'final'] as const;
const SERV = ['remover', 'tipo', 'plano', 'acesso', 'ordem', 'instalacao', 'portabilidade', 'operadora', 'simcard', 'valor', 'valor_anterior'] as const;

/** O formulário inteiro num dicionário só, com os nomes de campo da web (campo que não vai é campo em branco). */
function camposDe(f: FormularioEdicao): Campos {
  const c: Campos = {};
  const por = (nome: string, v: unknown) => (c[nome] = typeof v === 'boolean' ? v : v == null ? '' : String(v));
  for (const [k, v] of Object.entries(f.cab)) por(k, v);
  for (const p of f.produtos) for (const k of PROD) por(`p${p.id}_${k}`, p[k]);
  for (const s of f.servicos) for (const k of SERV) por(`s${s.id}_${k}`, s[k]);
  // O contrato vai sempre: campo que não chega é campo em branco, e a web apagaria o contrato gravado.
  for (const g of f.pagamentos) for (const k of ['forma', 'valor', 'nsu', 'parcelas', 'contrato'] as const) por(`pg${g.n}_${k}`, g[k]);
  return c;
}

/** Editar ou excluir a venda (/vendas/<id>/editar/). Só o SUPERADMIN; tudo vai para o histórico com o motivo. */
export default function EditarVenda() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const q = useFormularioEdicao(Number(id));
  return (
    <TelaModulo titulo={`Editar venda #${id}`} carregando={q.isPending || (q.isFetching && !q.data)} erro={q.isError && !q.data ? q.error : undefined}>
      {q.data ? <Formulario key={q.data.versao} id={Number(id)} f={q.data} aoRecarregar={() => void q.refetch()} /> : null}
    </TelaModulo>
  );
}

function Formulario({ id, f, aoRecarregar }: { id: number; f: FormularioEdicao; aoRecarregar: () => void }) {
  const salvar = useEditarVenda(id);
  const [c, setC] = useState<Campos>(() => camposDe(f));
  const [novos, setNovos] = useState<Novo[]>([]);
  const [buscando, setBuscando] = useState(false);
  const [excluindo, setExcluindo] = useState(false);
  const [erros, setErros] = useState<string[]>([]);
  const [pagamentos, setPagamentos] = useState(() => Math.max(1, f.pagamentos.filter((p) => p.existente || p.forma).length));
  const por = (nome: string) => (v: string | boolean) => setC((a) => ({ ...a, [nome]: v }));
  const t = (nome: string) => String(c[nome] ?? '');
  const b = (nome: string) => c[nome] === true;
  const planos = f.planos.map((p) => ({ valor: String(p.id), rotulo: `${p.nome} · ${reais(p.valor)}${p.ativo ? '' : ' (inativo)'}` }));

  function enviar() {
    setErros([]);
    const campos: Record<string, string | number | boolean> = { ...c, versao: f.versao, total_pagamentos: f.total_pagamentos, novos_produtos: novos.length };
    novos.forEach((n, k) => {
      campos[`np${k}_preco_id`] = n.p.id;
      campos[`np${k}_sku`] = n.p.sku || '';
      campos[`np${k}_serial`] = n.serial;
      campos[`np${k}_prateleira`] = n.prateleira;
      campos[`np${k}_valor_final`] = n.valor;
    });
    salvar.mutate(campos, {
      onSuccess: (r) => {
        if (r.ok) {
          Alert.alert('Pronto', r.mensagem);
          router.back();
        } else if (r.desatualizada) {
          Alert.alert('A venda mudou', r.erros.join('\n'), [{ text: 'Carregar de novo', onPress: aoRecarregar }]);
        } else {
          setErros(r.erros);
        }
      },
      onError: (e) => setErros([mensagemDoErro(e)]),
    });
  }

  return (
    <>
      <Bloco titulo="Venda e cliente">
        <DataEHora valor={t('data_venda')} aoMudar={por('data_venda')} />
        <SeletorTexto rotulo="Loja" todos={null} opcoes={f.lojas.map((l) => ({ valor: String(l.id), rotulo: l.nome }))} valor={t('loja')} aoMudar={por('loja')} />
        <SeletorTexto rotulo="Vendedor" todos={null} opcoes={f.vendedores.map((l) => ({ valor: String(l.id), rotulo: l.nome }))} valor={t('vendedor')} aoMudar={por('vendedor')} />
        <Campo rotulo="Cliente" value={t('cliente_nome')} onChangeText={por('cliente_nome')} maxLength={200} />
        <Campo rotulo="CPF / CNPJ" value={t('cliente_cpf')} onChangeText={por('cliente_cpf')} keyboardType="number-pad" ajuda="Trocar o CPF liga a venda ao cadastro desse CPF (ou cria um)." />
        <Campo rotulo="Telefone" value={t('cliente_telefone')} onChangeText={por('cliente_telefone')} keyboardType="phone-pad" />
        <SeletorTexto rotulo="Comprovante fiscal" todos={null} opcoes={f.comprovantes} valor={t('comprovante_fiscal')} aoMudar={por('comprovante_fiscal')} />
        <Alternar rotulo="Venda estoque avançado" valor={b('estoque_avancado')} aoMudar={por('estoque_avancado')} />
        {f.produtos.length ? <Alternar rotulo="Pago pelo Vivo+" valor={b('vivo_mais')} aoMudar={por('vivo_mais')} /> : null}
        <Campo rotulo="Observação" value={t('observacao')} onChangeText={por('observacao')} multiline maxLength={2000} />
      </Bloco>

      {f.produtos.map((p) => {
        const k = `p${p.id}_`;
        const aparelho = p.categoria === 'aparelho';
        return (
          <Bloco key={k} titulo={p.titulo}>
            <Alternar rotulo="Remover este produto" valor={b(`${k}remover`)} aoMudar={por(`${k}remover`)} />
            {b(`${k}remover`) ? null : (
              <>
                <Campo rotulo="Produto" value={t(`${k}nome`)} onChangeText={por(`${k}nome`)} maxLength={200} />
                <Campo rotulo={aparelho ? 'IMEI' : 'Serial'} value={t(`${k}serial`)} onChangeText={por(`${k}serial`)} maxLength={120} keyboardType={aparelho ? 'number-pad' : 'default'} autoCapitalize="characters" autoCorrect={false} />
                <Alternar rotulo="Prateleira infinita" valor={b(`${k}prateleira`)} aoMudar={por(`${k}prateleira`)} />
                <Campo rotulo="SKU" value={t(`${k}sku`)} onChangeText={por(`${k}sku`)} maxLength={60} autoCorrect={false} />
                <Campo rotulo="Cor" value={t(`${k}cor`)} onChangeText={por(`${k}cor`)} maxLength={60} />
                <CampoDinheiro rotulo="Valor de produto" valor={t(`${k}sugerido`)} aoMudar={por(`${k}sugerido`)} />
                <CampoDinheiro
                  rotulo="Valor final (cada um)"
                  valor={t(`${k}final`)}
                  aoMudar={por(`${k}final`)}
                  ajuda={`Calculado: ${reais(p.calculado)}${p.editado ? ' · editado à mão' : ''}. Sem mexer aqui, ele segue o recálculo.`}
                />
                <Renova rotulo="Renova Vini" k={`${k}rv`} campo="codigo" dica="RN-000000" b={b} t={t} por={por} />
                <Renova rotulo="Renova Alied" k={`${k}ra`} campo="pedido" dica="Nº do pedido" b={b} t={t} por={por} />
                <Renova rotulo="Renova Assurant" k={`${k}ras`} campo="pedido" dica="Pedido ou protocolo" b={b} t={t} por={por} />
              </>
            )}
          </Bloco>
        );
      })}

      {novos.map((n) => (
        <Bloco key={n.k} titulo={n.p.nome}>
          <Campo
            rotulo={n.p.categoria_slv === 'aparelho' ? 'IMEI' : 'Serial'}
            value={n.serial}
            onChangeText={(serial) => setNovos((a) => a.map((x) => (x.k === n.k ? { ...x, serial } : x)))}
            keyboardType={n.p.categoria_slv === 'aparelho' ? 'number-pad' : 'default'}
            maxLength={n.p.categoria_slv === 'aparelho' ? 15 : 120}
            autoCorrect={false}
          />
          <Alternar rotulo="Prateleira infinita" valor={n.prateleira} aoMudar={(prateleira) => setNovos((a) => a.map((x) => (x.k === n.k ? { ...x, prateleira } : x)))} />
          <CampoDinheiro rotulo="Valor final" valor={n.valor} aoMudar={(valor) => setNovos((a) => a.map((x) => (x.k === n.k ? { ...x, valor } : x)))} ajuda={n.p.valor_sugerido ? `Vazio usa o da tabela: ${reais(n.p.valor_sugerido)}.` : 'Sem preço na tabela para este plano: informe.'} />
          <Botao titulo="Tirar" variante="secundario" tamanho="sm" icone="trash-outline" onPress={() => setNovos((a) => a.filter((x) => x.k !== n.k))} />
        </Bloco>
      ))}
      <Botao titulo="Incluir produto" variante="secundario" icone="add" onPress={() => setBuscando(true)} />

      {f.servicos.map((s) => {
        const k = `s${s.id}_`;
        return (
          <Bloco key={k} titulo={s.titulo}>
            <Alternar rotulo="Remover este serviço" valor={b(`${k}remover`)} aoMudar={por(`${k}remover`)} />
            {b(`${k}remover`) ? null : (
              <>
                <SeletorTexto rotulo="Tipo" todos={null} opcoes={f.tipos_servico} valor={t(`${k}tipo`)} aoMudar={por(`${k}tipo`)} />
                <SeletorTexto rotulo="Plano" todos="Sem plano" opcoes={planos} valor={t(`${k}plano`)} aoMudar={por(`${k}plano`)} />
                <Campo rotulo="Número de acesso" value={t(`${k}acesso`)} onChangeText={por(`${k}acesso`)} keyboardType="phone-pad" />
                <CampoDinheiro rotulo="Valor do plano" valor={t(`${k}valor`)} aoMudar={por(`${k}valor`)} ajuda="Trocar o plano faz o valor seguir o do plano novo, a menos que você mude aqui também." />
                <CampoDinheiro rotulo="Valor anterior" valor={t(`${k}valor_anterior`)} aoMudar={por(`${k}valor_anterior`)} />
                <Campo rotulo="Nº da ordem (fibra)" value={t(`${k}ordem`)} onChangeText={por(`${k}ordem`)} maxLength={40} />
                <CampoDataExtra rotulo="Dia da instalação (alta de fibra)" iso={t(`${k}instalacao`)} aoMudar={por(`${k}instalacao`)} />
                <Campo rotulo="Serial do SimCard (troca)" value={t(`${k}simcard`)} onChangeText={por(`${k}simcard`)} keyboardType="number-pad" />
                <Alternar rotulo="Portabilidade" valor={b(`${k}portabilidade`)} aoMudar={por(`${k}portabilidade`)} />
                <SeletorTexto rotulo="Operadora de origem" todos="Nenhuma" opcoes={f.operadoras} valor={t(`${k}operadora`)} aoMudar={por(`${k}operadora`)} />
              </>
            )}
          </Bloco>
        );
      })}

      <Bloco titulo="Pagamento">
        <CampoDinheiro rotulo="Desconto no Pix" valor={t('desconto_pix')} aoMudar={por('desconto_pix')} ajuda="Repartido de novo entre os produtos, na proporção do valor." />
        <Texto variante="legenda" tom="fraco">
          Os pagamentos precisam somar o total dos produtos depois do desconto no Pix. Para tirar um, deixe sem forma.
        </Texto>
        {f.pagamentos.slice(0, pagamentos).map((g) => {
          const k = `pg${g.n}_`;
          return (
            <View key={k} className="gap-3 pt-2">
              <SeletorTexto rotulo={`Pagamento ${g.n + 1}`} todos="Sem forma" opcoes={f.formas} valor={t(`${k}forma`)} aoMudar={por(`${k}forma`)} />
              {t(`${k}forma`) ? (
                <>
                  <CampoDinheiro rotulo="Valor" valor={t(`${k}valor`)} aoMudar={por(`${k}valor`)} />
                  <View className="flex-row gap-3">
                    <View className="flex-1">
                      <Campo rotulo="NSU (cartão)" value={t(`${k}nsu`)} onChangeText={por(`${k}nsu`)} maxLength={30} />
                    </View>
                    <View className="flex-1">
                      <Campo rotulo="Parcelas" value={t(`${k}parcelas`)} onChangeText={por(`${k}parcelas`)} keyboardType="number-pad" maxLength={2} />
                    </View>
                  </View>
                  {(f.formas_contrato ?? ['AGORACRED', 'VIVO_PAY']).includes(t(`${k}forma`)) ? (
                    <Campo
                      rotulo="Número do contrato"
                      value={t(`${k}contrato`)}
                      onChangeText={(v) => por(`${k}contrato`)(v.replace(/[^0-9A-Za-z./-]/g, '').toUpperCase())}
                      autoCapitalize="characters"
                      autoCorrect={false}
                      maxLength={40}
                      ajuda="Obrigatório no Agora Cred e no Vivo Pay (venda antiga sem contrato continua editável)."
                    />
                  ) : null}
                </>
              ) : null}
            </View>
          );
        })}
        {pagamentos < f.pagamentos.length ? <Botao titulo="Adicionar pagamento" variante="fantasma" tamanho="sm" icone="add" onPress={() => setPagamentos(pagamentos + 1)} /> : null}
      </Bloco>

      <Bloco titulo="Salvar">
        <Campo rotulo="Motivo da alteração" placeholder="Ex.: IMEI digitado errado na loja" value={t('motivo')} onChangeText={por('motivo')} multiline maxLength={2000} ajuda="Vai junto de cada campo alterado no histórico da venda." />
        <CaixaErros erros={erros} titulo="Corrija antes de salvar" />
        <Botao titulo="Salvar alterações" icone="save-outline" carregando={salvar.isPending} desativado={!t('motivo').trim()} onPress={enviar} />
      </Bloco>
      <Botao titulo="Excluir a venda" variante="perigo" icone="trash-outline" onPress={() => setExcluindo(true)} />

      <BuscaProduto
        aberto={buscando}
        segmentacao={f.segmentacao_cliente}
        aoFechar={() => setBuscando(false)}
        aoEscolher={(p) => {
          setNovos((a) => [...a, { k: Math.max(0, ...a.map((x) => x.k)) + 1, p, serial: '', prateleira: false, valor: '' }]);
          setBuscando(false);
        }}
      />
      <Excluir id={id} f={f} aberta={excluindo} aoFechar={() => setExcluindo(false)} />
    </>
  );
}

function DataEHora({ valor, aoMudar }: { valor: string; aoMudar: (v: string) => void }) {
  const [dia, hora = ''] = valor.split('T');
  const [texto, setTexto] = useState(hora);
  return (
    <View className="flex-row gap-3">
      <View className="flex-1">
        <CampoDataExtra rotulo="Data da venda" iso={dia} aoMudar={(d) => aoMudar(d ? `${d}T${hora || '00:00'}` : '')} />
      </View>
      <View style={{ width: 110 }}>
        <Campo
          rotulo="Hora"
          value={texto}
          placeholder="00:00"
          keyboardType="number-pad"
          maxLength={5}
          onChangeText={(v) => {
            const n = v.replace(/\D/g, '').slice(0, 4);
            const h = n.length > 2 ? `${n.slice(0, 2)}:${n.slice(2)}` : n;
            setTexto(h);
            if (/^\d{2}:\d{2}$/.test(h) && dia) aoMudar(`${dia}T${h}`);
          }}
        />
      </View>
    </View>
  );
}

function Renova({ rotulo, k, campo, dica, b, t, por }: { rotulo: string; k: string; campo: string; dica: string; b: (n: string) => boolean; t: (n: string) => string; por: (n: string) => (v: string | boolean) => void }) {
  return (
    <>
      <Alternar rotulo={rotulo} valor={b(k)} aoMudar={por(k)} />
      {b(k) ? (
        <View className="flex-row gap-3">
          <View className="flex-1">
            <CampoDinheiro rotulo="Valor" valor={t(`${k}_valor`)} aoMudar={por(`${k}_valor`)} />
          </View>
          <View className="flex-1">
            <Campo rotulo={campo === 'codigo' ? 'Código' : 'Pedido'} placeholder={dica} value={t(`${k}_${campo}`)} onChangeText={por(`${k}_${campo}`)} maxLength={40} autoCapitalize="characters" autoCorrect={false} />
          </View>
        </View>
      ) : null}
    </>
  );
}

function Excluir({ id, f, aberta, aoFechar }: { id: number; f: FormularioEdicao; aberta: boolean; aoFechar: () => void }) {
  const excluir = useExcluirVenda(id);
  const [motivo, setMotivo] = useState('');
  const [confirmo, setConfirmo] = useState(false);
  const travada = f.bloqueios_exclusao.length > 0;
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Excluir a venda"
      subtitulo="Não tem volta. A fotografia completa fica no histórico."
      acao={{
        titulo: 'Excluir definitivamente',
        variante: 'perigo',
        carregando: excluir.isPending,
        desativado: travada || !confirmo || !motivo.trim(),
        onPress: () =>
          excluir.mutate(
            { motivo: motivo.trim(), versao: f.versao },
            {
              onSuccess: (r) => {
                aoFechar();
                Alert.alert('Venda excluída', r.mensagem);
                router.dismissTo('/modulo/vendas' as never);
              },
            },
          ),
      }}>
      <CaixaErros erros={f.bloqueios_exclusao} titulo="Esta venda não pode ser excluída" />
      {f.recebiveis > 0 ? (
        <Cartao style={{ padding: 14 }}>
          <LinhaValor rotulo="Contas a receber desta venda" valor={String(f.recebiveis)} />
        </Cartao>
      ) : null}
      {travada ? null : (
        <>
          <Campo rotulo="Motivo" value={motivo} onChangeText={setMotivo} multiline maxLength={2000} />
          <Alternar rotulo="Confirmo a exclusão" ajuda={`Venda #${id}`} valor={confirmo} aoMudar={setConfirmo} />
        </>
      )}
      <AvisoErro mensagem={excluir.isError ? mensagemDoErro(excluir.error) : null} />
    </Folha>
  );
}
