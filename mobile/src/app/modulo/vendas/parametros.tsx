import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Alternar, AvisoErro, Folha } from '@/components/chamados/folha';
import { EsqueletoBloco, TelaModulo } from '@/components/modulos/comum';
import { SeletorTexto } from '@/components/modulos/vendas/filtros';
import { CampoDinheiro } from '@/components/modulos/vendas/lancar/pecas';
import { Secao } from '@/components/modulos/vendas/pecas';
import { useBuscaAdiada } from '@/components/modulos/vendas/tela-lista';
import { Botao, Campo, Pressionavel, Segmentado, Selo, Texto } from '@/components/ui';
import { useParametros, usePlanosForaParametros, useSalvarParametro } from '@/hooks/modulos/vendas_gestao';
import { mensagemDoErro } from '@/services/api';
import type { AdicionalParam, Parametros, PlanoForaParam, PlanoParam } from '@/services/modulos/vendas_gestao';
import { numero, reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

type Aba = 'planos' | 'adicionais' | 'regras' | 'fora';
type Edicao = { parte: 'plano' | 'fora'; item?: PlanoParam; segmentacao?: string } | { parte: 'adicional'; item?: AdicionalParam };

/** /vendas/parametros/: planos, adicionais, Vivo+, categorias com serial e planos fora da listagem. */
export default function ParametrosDeVendas() {
  const q = useParametros();
  const d = q.data;
  const [aba, setAba] = useState<Aba>('planos');
  const [editando, setEditando] = useState<Edicao | null>(null);

  return (
    <TelaModulo titulo="Parametrização" subtitulo="O que a venda nova usa" carregando={q.isPending} erro={q.isError && !d ? q.error : undefined} aoAtualizar={() => void q.refetch()} atualizando={q.isRefetching}>
      {d ? (
        <>
          <Segmentado
            opcoes={[
              { valor: 'planos', rotulo: 'Planos' },
              { valor: 'adicionais', rotulo: 'Adicionais' },
              { valor: 'regras', rotulo: 'Regras' },
              { valor: 'fora', rotulo: 'Fora da lista' },
            ]}
            valor={aba}
            aoMudar={setAba}
          />
          {aba === 'planos' ? (
            <>
              <Botao titulo="Novo plano" icone="add" variante="secundario" onPress={() => setEditando({ parte: 'plano', segmentacao: d.grupos[0]?.chave })} />
              {d.grupos.map((g) => (
                <Secao key={g.chave} titulo={`${g.rotulo} (${g.planos.length})`} icone="cellular-outline">
                  {g.planos.map((p) => (
                    <Linha key={p.id} nome={p.nome} valor={reais(p.valor)} ativo={p.ativo} aoTocar={() => setEditando({ parte: 'plano', item: p })} />
                  ))}
                  {g.planos.length ? null : <Vazio texto="Nenhum plano." />}
                </Secao>
              ))}
            </>
          ) : null}
          {aba === 'adicionais' ? (
            <>
              <Botao titulo="Novo adicional" icone="add" variante="secundario" onPress={() => setEditando({ parte: 'adicional' })} />
              {d.tipos_adicional.map((t) => {
                const itens = d.adicionais.filter((a) => a.tipo === t.valor);
                return (
                  <Secao key={t.valor} titulo={`${t.rotulo} (${itens.length})`} icone="add-circle-outline">
                    {itens.map((a) => (
                      <Linha key={a.id} nome={a.nome} valor={reais(a.valor)} ativo={a.ativo} aoTocar={() => setEditando({ parte: 'adicional', item: a })} />
                    ))}
                    {itens.length ? null : <Vazio texto="Nenhum adicional." />}
                  </Secao>
                );
              })}
            </>
          ) : null}
          {aba === 'regras' ? <Regras d={d} /> : null}
          {aba === 'fora' ? <Fora d={d} aoEditar={setEditando} /> : null}

          {aba !== 'fora' && d.historico.length ? (
            <Secao titulo="Histórico" icone="time-outline">
              {d.historico.map((h, i) => (
                <View key={i} className="gap-0.5 py-2">
                  <Texto variante="legenda">{`${h.registro} · ${h.campo}`}</Texto>
                  <Texto variante="legenda" tom="suave">{`${h.antes || '—'} → ${h.depois || '—'}`}</Texto>
                  <Texto variante="legenda" tom="fraco">{`${h.por} · ${dataHora(h.quando)}`}</Texto>
                </View>
              ))}
            </Secao>
          ) : null}
          {editando ? <Editor e={editando} d={d} aoFechar={() => setEditando(null)} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

const Vazio = ({ texto }: { texto: string }) => (
  <Texto variante="legenda" tom="fraco" className="py-2">
    {texto}
  </Texto>
);

function Linha({ nome, valor, ativo, detalhe, aoTocar }: { nome: string; valor: string; ativo: boolean; detalhe?: string; aoTocar: () => void }) {
  return (
    <Pressionavel onPress={aoTocar} accessibilityLabel={`Editar ${nome}`} escala={0.99} style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 10 }}>
      <View className="flex-1 gap-0.5">
        <Texto variante="corpoForte" tom={ativo ? 'padrao' : 'fraco'}>
          {nome}
        </Texto>
        {detalhe ? (
          <Texto variante="legenda" tom="fraco">
            {detalhe}
          </Texto>
        ) : null}
      </View>
      {ativo ? null : <Selo texto="Inativo" cor="#6B7280" ponto={false} />}
      <Texto variante="corpoForte">{valor}</Texto>
    </Pressionavel>
  );
}

function Editor({ e, d, aoFechar }: { e: Edicao; d: Parametros; aoFechar: () => void }) {
  const salvar = useSalvarParametro();
  const item = e.item;
  const [nome, setNome] = useState(item?.nome ?? '');
  const [valor, setValor] = useState(item ? numero(item.valor, 2) : '');
  const [ativo, setAtivo] = useState(item?.ativo ?? true);
  const [grupo, setGrupo] = useState(e.parte === 'adicional' ? (e.item?.tipo ?? d.tipos_adicional[0]?.valor ?? '') : (e.item?.segmentacao ?? e.segmentacao ?? d.segmentacoes[0]?.valor ?? ''));
  const titulo = { plano: 'plano', adicional: 'adicional', fora: 'plano fora da lista' }[e.parte];
  return (
    <Folha
      aberta
      aoFechar={aoFechar}
      titulo={item ? `Editar ${titulo}` : `Novo ${titulo}`}
      acao={{
        titulo: 'Salvar',
        carregando: salvar.isPending,
        desativado: !nome.trim() || !valor,
        onPress: () =>
          salvar.mutate({ parte: e.parte, corpo: { ...(item ? { id: item.id } : {}), nome: nome.trim(), valor, ativo, ...(e.parte === 'adicional' ? { tipo: grupo } : { segmentacao: grupo }) } }, { onSuccess: aoFechar }),
      }}>
      <Campo rotulo="Nome" value={nome} onChangeText={setNome} maxLength={120} />
      <SeletorTexto rotulo={e.parte === 'adicional' ? 'Tipo' : 'Segmentação'} todos={null} opcoes={e.parte === 'adicional' ? d.tipos_adicional : d.segmentacoes} valor={grupo} aoMudar={setGrupo} />
      <CampoDinheiro rotulo="Valor" valor={valor} aoMudar={setValor} />
      <Alternar rotulo="Ativo" ajuda="Inativo não aparece para quem lança venda." valor={ativo} aoMudar={setAtivo} />
      <AvisoErro mensagem={salvar.isError ? mensagemDoErro(salvar.error) : null} />
    </Folha>
  );
}

function Regras({ d }: { d: Parametros }) {
  const vivo = useSalvarParametro();
  const serial = useSalvarParametro();
  const [pct, setPct] = useState(numero(d.vivo_mais, 2));
  const [marcadas, setMarcadas] = useState(d.categorias_serial.filter((c) => c.exige).map((c) => c.nome));
  const mudou = d.categorias_serial.some((c) => c.exige !== marcadas.includes(c.nome));
  return (
    <>
      <Secao titulo="Pago pelo Vivo+" icone="pricetag-outline">
        <View className="gap-3 py-2">
          <Campo rotulo="Percentual de desconto" value={pct} onChangeText={(v) => setPct(v.replace(/[^0-9.,]/g, ''))} keyboardType="decimal-pad" ajuda="Vale para as vendas lançadas daqui para a frente." />
          <AvisoErro mensagem={vivo.isError ? mensagemDoErro(vivo.error) : null} />
          <Botao titulo="Salvar percentual" tamanho="sm" carregando={vivo.isPending} desativado={!pct} onPress={() => vivo.mutate({ parte: 'vivo-mais', corpo: { percentual: pct } }, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem) })} />
        </View>
      </Secao>
      <Secao titulo="Categorias que exigem serial" icone="barcode-outline">
        {d.categorias_serial.map((c) => (
          <Alternar
            key={c.nome}
            rotulo={c.nome}
            ajuda={`${c.produtos} ${c.produtos === 1 ? 'produto' : 'produtos'}`}
            valor={marcadas.includes(c.nome)}
            aoMudar={(v) => setMarcadas(v ? [...marcadas, c.nome] : marcadas.filter((x) => x !== c.nome))}
          />
        ))}
        <View className="gap-2 py-2">
          <AvisoErro mensagem={serial.isError ? mensagemDoErro(serial.error) : null} />
          <Botao titulo="Salvar categorias" tamanho="sm" carregando={serial.isPending} desativado={!mudou} onPress={() => serial.mutate({ parte: 'serial', corpo: { categorias: marcadas } }, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem) })} />
        </View>
      </Secao>
    </>
  );
}

function Fora({ d, aoEditar }: { d: Parametros; aoEditar: (e: Edicao) => void }) {
  const { texto, setTexto, busca } = useBuscaAdiada();
  const achados = usePlanosForaParametros(busca);
  const importar = useSalvarParametro();
  const itens: PlanoForaParam[] = busca.length >= 2 ? (achados.data ?? []) : d.planos_fora;
  return (
    <>
      <Campo icone="search" placeholder="Buscar plano" value={texto} onChangeText={setTexto} autoCorrect={false} />
      <View className="flex-row gap-3">
        <View className="flex-1">
          <Botao titulo="Novo" icone="add" variante="secundario" tamanho="sm" onPress={() => aoEditar({ parte: 'fora' })} />
        </View>
        <View className="flex-1">
          <Botao
            titulo="Atualizar do Vivo GO"
            icone="sync-outline"
            variante="secundario"
            tamanho="sm"
            carregando={importar.isPending}
            onPress={() => importar.mutate({ parte: 'fora', corpo: { acao: 'importar' } }, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem) })}
          />
        </View>
      </View>
      <AvisoErro mensagem={importar.isError ? mensagemDoErro(importar.error) : null} />
      {busca.length >= 2 && achados.isPending ? (
        <EsqueletoBloco linhas={4} />
      ) : (
        <Secao titulo={busca.length >= 2 ? `${itens.length} encontrados` : `${itens.length} de ${d.planos_fora_total}`} icone="list-outline">
          {itens.map((p) => (
            <Linha key={p.id} nome={p.nome} valor={reais(p.valor)} ativo={p.ativo} detalhe={[`${p.vendas} vendas`, p.manual ? 'cadastrado à mão' : ''].filter(Boolean).join(' · ')} aoTocar={() => aoEditar({ parte: 'fora', item: p })} />
          ))}
          {itens.length ? null : <Vazio texto="Nenhum plano." />}
        </Secao>
      )}
    </>
  );
}
