/** Peças da Auditoria D-1: cartão da venda na esteira, o que foi decidido, as contestações e o formulário da conferência. */
import { useState } from 'react';
import { View } from 'react-native';

import { AvisoErro } from '@/components/chamados/folha';
import { CampoDataExtra, SeletorTexto } from '@/components/modulos/vendas/filtros';
import { Botao, Campo, Cartao, Icone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Correcao, DetalheD1, OpcoesD1, StatusD1, TipoCorrecao, VendaD1, VerificacaoD1 } from '@/services/modulos/vendas_gestao';
import { reais } from '@/utils/dinheiro';

import { CampoDinheiro, Escolha } from './lancar/pecas';

export const COR_D1: Record<StatusD1, string> = { PENDENTE: '#6B7280', CONFORME: estado.sucesso, DIVERGENTE: estado.perigo, CONTESTADA: estado.alerta };
export const ROTULO_D1: Record<StatusD1, string> = { PENDENTE: 'Pendente', CONFORME: 'Conforme', DIVERGENTE: 'Divergente', CONTESTADA: 'Contestada' };
const COR_ALERTA = { alto: estado.perigo, medio: estado.alerta, baixo: '#6B7280' } as const;

export const atencao = (v: VendaD1) => v.alertas.filter((a) => a.nivel !== 'baixo').length;

export function CartaoVendaD1({ v, aoTocar, comDia = false }: { v: VendaD1; aoTocar: () => void; comDia?: boolean }) {
  const alertas = atencao(v);
  return (
    <Cartao onPress={aoTocar} acessibilidade={`Conferir venda ${v.id}`} style={{ padding: 14, gap: 6 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {v.cliente || 'Sem cliente'}
        </Texto>
        <Texto variante="corpoForte">{reais(v.receita)}</Texto>
      </View>
      <Texto variante="legenda" tom="fraco" numberOfLines={2}>
        {[`#${v.id}`, comDia ? v.dia.split('-').reverse().join('/') : v.hora, v.pdv, v.vendedor].filter(Boolean).join(' · ')}
      </Texto>
      {v.itens.length ? (
        <Texto variante="legenda" tom="suave" numberOfLines={2}>
          {v.itens.join(' · ')}
        </Texto>
      ) : null}
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={ROTULO_D1[v.status] ?? v.status} cor={COR_D1[v.status] ?? '#6B7280'} />
        {v.contestacao_aberta ? <Selo texto="Contestação aberta" cor={estado.alerta} /> : null}
        {alertas ? <Selo texto={`${alertas} ${alertas === 1 ? 'ponto' : 'pontos'} de atenção`} cor={estado.perigo} ponto={false} /> : null}
      </View>
      {v.correcao ? (
        <Texto variante="legenda" tom="suave" numberOfLines={2}>
          {v.correcao}
        </Texto>
      ) : null}
    </Cartao>
  );
}

/** O que a conferência decidiu, o impacto na receita e as contestações. */
export function ResumoVerificacao({ ver, semTitulo = false }: { ver: VerificacaoD1; semTitulo?: boolean }) {
  const cores = useCores();
  return (
    <View className="gap-2">
      {semTitulo ? null : (
        <Texto variante="corpoForte">
          {ver.status === 'CONFORME' ? 'Conforme' : 'Divergente'}
          {ver.revertida ? ' · correção desfeita' : ''}
        </Texto>
      )}
      <Texto variante="legenda" tom="fraco">
        {[ver.por, ver.em].filter(Boolean).join(' · ')}
      </Texto>
      {ver.correcoes.map((c, i) => (
        <View key={i}>
          <Texto variante="legenda">{c.resumo || c.rotulo}</Texto>
          <Texto variante="legenda" tom="fraco">{`Ação: ${c.acao}`}</Texto>
        </View>
      ))}
      {ver.observacao ? <Texto variante="legenda" tom="suave">{`Obs.: ${ver.observacao}`}</Texto> : null}
      {ver.receita_antes != null ? (
        <Texto variante="legenda" tom="suave">{`Receita: ${reais(ver.receita_antes)} → ${reais(ver.receita_depois)}`}</Texto>
      ) : null}
      {ver.contestacoes.map((c) => (
        <View key={c.id} style={{ borderTopWidth: 1, borderTopColor: cores.bordaSuave, paddingTop: 8, gap: 3 }}>
          <Texto variante="corpoForte">{`Contestação ${c.rotulo.toLowerCase()}`}</Texto>
          <Texto variante="legenda">{c.texto}</Texto>
          <Texto variante="legenda" tom="fraco">
            {[c.autor, c.em].filter(Boolean).join(' · ')}
          </Texto>
          {c.resposta || c.decidido_por ? <Texto variante="legenda" tom="suave">{`${c.decidido_por} em ${c.decidido_em}${c.resposta ? `: ${c.resposta}` : ''}`}</Texto> : null}
        </View>
      ))}
    </View>
  );
}

type Feito = { status: 'CONFORME' | 'DIVERGENTE'; correcoes: Correcao[]; observacao: string };

/** Pontos de atenção e a conferência: conforme, ou divergente com uma ou mais correções. */
export function FormularioVerificacao({ v, opcoes, gravando, erro, aoSalvar }: { v: DetalheD1; opcoes: OpcoesD1; gravando: boolean; erro: string | null; aoSalvar: (f: Feito) => void }) {
  const [status, setStatus] = useState<'CONFORME' | 'DIVERGENTE' | null>(null);
  const [feitas, setFeitas] = useState<Correcao[]>([]);
  const [atual, setAtual] = useState<Correcao>({ tipo: '' });
  const [obs, setObs] = useState('');
  const [falta, setFalta] = useState<string | null>(null);
  const def = opcoes.correcoes.find((c) => c.tipo === atual.tipo);
  const itens = def ? itensDe(def, v) : [];

  function comecar(tipo: string, item?: string) {
    const novo = opcoes.correcoes.find((c) => c.tipo === tipo);
    setFalta(null);
    setAtual({ tipo, item: item ?? (novo ? (itensDe(novo, v)[0]?.valor ?? '') : '') });
  }

  /** A correção que está na tela, conferida; null = falta alguma coisa (já avisou). */
  function ler(): Correcao | null {
    if (!def) return null;
    const campo = def.campos.filter((x) => !x.endsWith('?')).find((x) => !atual[x]);
    if (campo) {
      setFalta(`Preencha: ${campo}.`);
      return null;
    }
    if (def.alvo !== 'venda' && !atual.item) {
      setFalta('Escolha o item da venda.');
      return null;
    }
    setFalta(null);
    return atual;
  }

  function salvar() {
    if (!status) return;
    let todas = status === 'CONFORME' ? [] : feitas;
    if (status === 'DIVERGENTE' && def) {
      const c = ler();
      if (!c) return;
      if (!todas.some((x) => x.tipo === c.tipo && x.item === c.item)) todas = [...todas, c];
    }
    aoSalvar({ status, correcoes: todas, observacao: obs.trim() });
  }

  const rotulo = (c: Correcao) => {
    const d = opcoes.correcoes.find((x) => x.tipo === c.tipo);
    return [d?.rotulo, d && itensDe(d, v).find((i) => i.valor === c.item)?.rotulo, c.penalidade, c.valor].filter(Boolean).join(' · ');
  };

  return (
    <Cartao style={{ padding: 16, gap: 14 }}>
      <Texto variante="titulo3">Conferência</Texto>
      {v.alertas.map((a, i) => (
        <View key={i} className="flex-row items-start gap-2">
          <Icone nome="warning-outline" tamanho={16} cor={COR_ALERTA[a.nivel]} />
          <View className="flex-1 gap-1">
            <Texto variante="legenda">{a.txt}</Texto>
            {a.sugere ? (
              <Pressionavel
                onPress={() => {
                  setStatus('DIVERGENTE');
                  comecar(a.sugere as string, a.item);
                }}
                accessibilityLabel="Usar a correção sugerida">
                <Texto variante="legenda" tom="marca">
                  {`Corrigir: ${opcoes.correcoes.find((c) => c.tipo === a.sugere)?.rotulo ?? 'sugestão'}`}
                </Texto>
              </Pressionavel>
            ) : null}
          </View>
        </View>
      ))}
      <Escolha
        opcoes={[
          { valor: 'CONFORME', rotulo: 'Conforme' },
          { valor: 'DIVERGENTE', rotulo: 'Divergente' },
        ]}
        valor={status}
        aoMudar={setStatus}
      />
      {status === 'DIVERGENTE' ? (
        <View className="gap-3">
          {feitas.map((c, i) => (
            <View key={i} className="flex-row items-center gap-2">
              <Texto variante="legenda" className="flex-1">
                {rotulo(c)}
              </Texto>
              <Pressionavel onPress={() => setFeitas(feitas.filter((_, k) => k !== i))} hitSlop={10} accessibilityLabel="Tirar esta correção">
                <Icone nome="close-circle" tamanho={20} cor={estado.perigo} />
              </Pressionavel>
            </View>
          ))}
          <SeletorTexto rotulo="Correção" todos="Nenhuma" opcoes={opcoes.correcoes.map((c) => ({ valor: c.tipo, rotulo: `${c.rotulo} → ${c.acao}` }))} valor={atual.tipo} aoMudar={(t) => comecar(t)} />
          {def ? (
            <>
              {def.dica ? (
                <Texto variante="legenda" tom="fraco">
                  {def.dica}
                </Texto>
              ) : null}
              {def.alvo !== 'venda' ? <SeletorTexto rotulo="Item" todos={null} opcoes={itens} valor={atual.item ?? ''} aoMudar={(item) => setAtual({ ...atual, item })} /> : null}
              <CamposCorrecao key={atual.tipo} def={def} c={atual} opcoes={opcoes} aoMudar={(k, x) => setAtual((a) => ({ ...a, [k]: x }))} />
              <Botao
                titulo="Incluir e somar outra correção"
                variante="secundario"
                tamanho="sm"
                icone="add"
                onPress={() => {
                  const c = ler();
                  if (!c) return;
                  if (!feitas.some((x) => x.tipo === c.tipo && x.item === c.item)) setFeitas([...feitas, c]);
                  setAtual({ tipo: '' });
                }}
              />
            </>
          ) : null}
        </View>
      ) : null}
      <Campo rotulo="Observação (opcional)" value={obs} onChangeText={setObs} multiline />
      <Texto variante="legenda" tom="fraco">
        O vendedor é avisado no sino quando a venda dele é alterada e pode contestar.
      </Texto>
      <AvisoErro mensagem={falta ?? erro} />
      <Botao titulo="Salvar conferência" icone="checkmark-outline" carregando={gravando} desativado={!status || (status === 'DIVERGENTE' && !feitas.length && !def && !obs.trim())} onPress={salvar} />
    </Cartao>
  );
}

function itensDe(def: TipoCorrecao, v: DetalheD1) {
  const produtos = def.alvo === 'servico' || def.alvo === 'venda' ? [] : v.produtos.filter((p) => !p.excluido).map((p) => ({ valor: p.ref, rotulo: `${p.nome} (${reais(p.valor)})` }));
  const servicos = def.alvo === 'produto' || def.alvo === 'venda' ? [] : v.servicos.filter((s) => !s.excluido).map((s) => ({ valor: s.ref, rotulo: `${s.tipo ? `${s.tipo}: ` : ''}${s.nome} (${reais(s.valor)})` }));
  return [...servicos, ...produtos];
}

function CamposCorrecao({ def, c, opcoes, aoMudar }: { def: TipoCorrecao; c: Correcao; opcoes: OpcoesD1; aoMudar: (campo: string, v: string) => void }) {
  const tem = (n: string) => def.campos.some((x) => x.replace('?', '') === n);
  return (
    <>
      {tem('penalidade') ? <SeletorTexto rotulo="Penalidade" todos={null} opcoes={opcoes.penalidades.map((p) => ({ valor: p, rotulo: p }))} valor={c.penalidade ?? ''} aoMudar={(v) => aoMudar('penalidade', v)} /> : null}
      {tem('plano') ? (
        <SeletorTexto rotulo="Plano correto" todos={null} opcoes={opcoes.planos.map((p) => ({ valor: String(p.id), rotulo: `${p.seg} · ${p.nome} (${reais(p.valor)})` }))} valor={c.plano ?? ''} aoMudar={(v) => aoMudar('plano', v)} />
      ) : null}
      {tem('valor') ? <CampoDinheiro rotulo="Valor correto" valor={c.valor ?? ''} aoMudar={(v) => aoMudar('valor', v)} ajuda={def.campos.includes('valor?') ? 'Opcional: vazio usa o valor do plano.' : undefined} /> : null}
      {tem('linha') ? <Campo rotulo="Linha correta" value={c.linha ?? ''} onChangeText={(v) => aoMudar('linha', v)} keyboardType="phone-pad" placeholder="27 99999-9999" /> : null}
      {tem('produto') ? <Campo rotulo="Produto correto" value={c.produto ?? ''} onChangeText={(v) => aoMudar('produto', v)} maxLength={200} /> : null}
      {tem('serial') ? <Campo rotulo="Serial / IMEI correto" value={c.serial ?? ''} onChangeText={(v) => aoMudar('serial', v)} maxLength={120} autoCapitalize="characters" autoCorrect={false} /> : null}
      {tem('documento') ? <Campo rotulo="CPF / CNPJ correto" value={c.documento ?? ''} onChangeText={(v) => aoMudar('documento', v)} keyboardType="number-pad" /> : null}
      {tem('data') ? <CampoDataExtra rotulo="Data correta" iso={c.data ?? ''} aoMudar={(v) => aoMudar('data', v)} /> : null}
      {tem('loja') ? <SeletorTexto rotulo="Loja correta" todos={null} opcoes={opcoes.lojas.map((l) => ({ valor: String(l.id), rotulo: l.nome }))} valor={c.loja ?? ''} aoMudar={(v) => aoMudar('loja', v)} /> : null}
      {tem('vendedor') ? (
        <SeletorTexto
          rotulo="Vendedor correto"
          todos={null}
          opcoes={opcoes.vendedores.map((u) => ({ valor: String(u.id), rotulo: u.loja ? `${u.nome} · ${u.loja}` : u.nome }))}
          valor={c.vendedor ?? ''}
          aoMudar={(v) => aoMudar('vendedor', v)}
        />
      ) : null}
    </>
  );
}
