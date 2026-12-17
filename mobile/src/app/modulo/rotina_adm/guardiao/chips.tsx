/**
 * Visão Guardião · Gestão de Mercadorias (antes Chips e Películas; /rotina-adm/guardiao/chips/, 09/12/2026): entrega a cada consultor (ICCID ou
 * serial, ou película por quantidade), a situação de cada item, o resumo por consultor e as divergências
 * automáticas com a conciliação SAP × Vivo GO. Entregar, transferir, devolver, dar baixa e tratar divergência
 * passam pelas próprias views da web.
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, Modal, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { TelaModulo } from '@/components/modulos/comum';
import { COR_ROTINA, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, EstadoVazio, Pressionavel, Segmentado, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAcaoChips, useChips } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type AcaoChips, type EntregaChips, type ItemChip, rotinaAdm } from '@/services/modulos/rotina_adm';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const COR_SITUACAO: Record<ItemChip['situacao'], string> = {
  COM_CONSULTOR: estado.info,
  VENDIDO: estado.sucesso,
  DEVOLVIDO: '#6B7280',
  DIVERGENTE: estado.perigo,
};

function hojeIso() {
  const h = new Date();
  return `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, '0')}-${String(h.getDate()).padStart(2, '0')}`;
}

export default function ChipsPeliculas() {
  const p = useLocalSearchParams<{ loja?: string }>();
  const [loja, setLoja] = useState<number | null>(p.loja ? Number(p.loja) : null);
  const [situacao, setSituacao] = useState('');
  const [busca, setBusca] = useState('');
  const [buscaAplicada, setBuscaAplicada] = useState('');
  const consulta = useChips({ loja, situacao, busca: buscaAplicada });
  const d = consulta.data;
  const [entregar, setEntregar] = useState(false);
  const [acao, setAcao] = useState<{ item: ItemChip; qual: AcaoChips['acao'] } | null>(null);
  const conferir = useAcaoChips((l: number | null) => rotinaAdm.chipsConferir(l));
  const lojaId = d?.gestor ? (d.loja?.id ?? null) : null;

  function aviso(r: { mensagem: string }) {
    Alert.alert('Pronto', r.mensagem);
  }

  return (
    <TelaModulo
      titulo="Gestão de Mercadorias"
      subtitulo={d?.loja?.nome ?? 'Visão Guardião'}
      carregando={consulta.isPending}
      erro={consulta.error}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      direita={d?.url_web ? <BotaoIcone icone="globe-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(d.url_web ?? '', 'Gestão de Mercadorias')} /> : undefined}>
      {d ? (
        <>
          {d.gestor && d.lojas.length ? (
            <Seletor rotulo="Loja" placeholder="Escolha a loja" itens={d.lojas} valor={d.loja?.id ?? null} aoEscolher={setLoja} />
          ) : null}
          {!d.loja ? (
            <EstadoVazio icone="storefront-outline" titulo="Sem loja" texto="Seu setor principal não é uma loja." />
          ) : (
            <>
              {d.totais ? (
                <View className="flex-row flex-wrap gap-2">
                  <Numero rotulo="Com consultores" valor={d.totais.em_maos} cor={estado.info} />
                  <Numero rotulo="Vendidos" valor={d.totais.vendidos} cor={estado.sucesso} />
                  <Numero rotulo="Divergentes" valor={d.totais.divergentes} cor={estado.perigo} />
                  <Numero rotulo="Devolvidos" valor={d.totais.devolvidos} cor="#6B7280" />
                </View>
              ) : null}
              <Texto variante="legenda" tom="fraco">
                {d.conferindo
                  ? 'Conferindo com o SAP e o Vivo GO agora…'
                  : d.ultima_conferencia
                    ? `Última conferência com o SAP: ${dataHora(d.ultima_conferencia)}`
                    : 'Ainda não conferido com o SAP.'}
              </Texto>
              {d.pode_registrar ? (
                <View className="flex-row gap-2">
                  <View className="flex-1">
                    <Botao titulo="Entregar" icone="add-circle-outline" onPress={() => setEntregar(true)} />
                  </View>
                  <View className="flex-1">
                    <Botao
                      titulo="Conferir agora"
                      icone="sync-outline"
                      variante="secundario"
                      carregando={conferir.isPending}
                      onPress={() => conferir.mutate(lojaId, { onSuccess: aviso, onError: (e) => Alert.alert('Não deu para conferir', mensagemDoErro(e)) })}
                    />
                  </View>
                </View>
              ) : null}

              {d.divergentes.length ? (
                <View className="gap-2">
                  <TituloSecao titulo={`Divergências (${d.divergentes.length})`} />
                  {d.divergentes.map((i) => (
                    <LinhaItem key={`d${i.id}`} i={i} aoTocar={d.pode_registrar ? () => setAcao({ item: i, qual: 'tratar' }) : undefined} />
                  ))}
                </View>
              ) : null}

              {d.resumo.length ? (
                <View className="gap-2">
                  <TituloSecao titulo="Por consultor" />
                  {d.resumo.map((r, idx) => (
                    <Cartao key={r.consultor?.id ?? `s${idx}`} style={{ padding: 12, gap: 4 }}>
                      <Texto variante="corpoForte" numberOfLines={1}>
                        {r.consultor?.nome ?? 'Sem consultor'}
                      </Texto>
                      <Texto variante="legenda" tom="suave">
                        {`Recebeu ${r.recebidos} (${r.chips} chip · ${r.peliculas} película) · em mãos ${r.em_maos} · vendidos ${r.vendidos}${r.divergentes ? ` · ${r.divergentes} divergente(s)` : ''}${r.devolvidos ? ` · devolvidos ${r.devolvidos}` : ''}`}
                      </Texto>
                    </Cartao>
                  ))}
                </View>
              ) : null}

              <View className="gap-2">
                <TituloSecao titulo={`Itens (${d.itens_total})`} />
                <Campo
                  icone="search"
                  placeholder="ICCID, serial, produto ou venda"
                  value={busca}
                  onChangeText={setBusca}
                  onSubmitEditing={() => setBuscaAplicada(busca.trim())}
                  returnKeyType="search"
                  autoCapitalize="none"
                  autoCorrect={false}
                />
                <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: 8 }}>
                  <Chip rotulo="Todas" ativo={!situacao} onPress={() => setSituacao('')} />
                  {d.situacoes.map((s) => (
                    <Chip key={s.valor} rotulo={s.nome} ativo={situacao === s.valor} onPress={() => setSituacao(s.valor)} />
                  ))}
                </ScrollView>
                {d.itens.length ? (
                  d.itens.map((i) => (
                    <LinhaItem
                      key={i.id}
                      i={i}
                      aoTocar={
                        d.pode_registrar && (i.situacao === 'COM_CONSULTOR' || i.situacao === 'DIVERGENTE')
                          ? () => setAcao({ item: i, qual: i.situacao === 'DIVERGENTE' ? 'tratar' : 'devolver' })
                          : undefined
                      }
                    />
                  ))
                ) : (
                  <EstadoVazio icone="cellular-outline" titulo="Nenhum item" texto="Nada entregue com esses filtros." />
                )}
                {d.itens_total > d.itens.length ? (
                  <Texto variante="legenda" tom="fraco">{`Mostrando ${d.itens.length} de ${d.itens_total}. Filtre ou veja tudo no portal.`}</Texto>
                ) : null}
              </View>
            </>
          )}
          {entregar && d.loja ? <Entregar consultores={d.consultores} loja={lojaId} aoFechar={() => setEntregar(false)} aoFeito={aviso} /> : null}
          {acao ? <AcaoItem item={acao.item} inicial={acao.qual} consultores={d.consultores} resolucoes={d.resolucoes} loja={lojaId} aoFechar={() => setAcao(null)} aoFeito={aviso} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function Numero({ rotulo, valor, cor }: { rotulo: string; valor: number; cor: string }) {
  return (
    <Cartao style={{ padding: 12, gap: 2, flexBasis: '47%', flexGrow: 1 }}>
      <Texto variante="titulo2" style={{ color: cor }}>
        {String(valor)}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        {rotulo}
      </Texto>
    </Cartao>
  );
}

function LinhaItem({ i, aoTocar }: { i: ItemChip; aoTocar?: () => void }) {
  return (
    <Cartao onPress={aoTocar} acessibilidade={`${i.tipo_nome} ${i.codigo || i.descricao}`} style={{ padding: 12, gap: 4 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {`${i.tipo_nome} ${i.codigo || i.descricao}${i.quantidade > 1 ? ` × ${i.quantidade}` : ''}`}
        </Texto>
        <Selo texto={i.situacao_nome} cor={COR_SITUACAO[i.situacao] ?? COR_ROTINA} />
      </View>
      <Texto variante="legenda" tom="suave" numberOfLines={1}>
        {[i.consultor?.nome, i.entregue_em ? `entregue ${dataHora(i.entregue_em)}` : ''].filter(Boolean).join(' · ')}
      </Texto>
      {i.motivo_nome ? (
        <Texto variante="legenda" style={{ color: estado.perigo }}>
          {`${i.motivo_nome}${i.detalhe ? `: ${i.detalhe}` : ''}`}
        </Texto>
      ) : null}
      {i.venda_id ? (
        <Texto variante="legenda" tom="fraco">{`Venda ${i.venda_id}${i.venda_vendedor ? ` · ${i.venda_vendedor}` : ''}${i.venda_nf ? ` · NF ${i.venda_nf}` : ''}`}</Texto>
      ) : null}
    </Cartao>
  );
}

function Folha({ titulo, aoFechar, children }: { titulo: string; aoFechar: () => void; children: React.ReactNode }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible transparent animationType="slide" onRequestClose={aoFechar}>
      <Pressionavel onPress={aoFechar} escala={1} style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.4)' }} accessibilityLabel="Fechar">
        <View />
      </Pressionavel>
      <ScrollView
        style={{ flexGrow: 0, maxHeight: '85%', backgroundColor: cores.superficie, borderTopLeftRadius: 24, borderTopRightRadius: 24 }}
        contentContainerStyle={{ padding: 20, gap: 14, paddingBottom: Math.max(insets.bottom, 20) }}
        keyboardShouldPersistTaps="handled">
        <Texto variante="titulo3">{titulo}</Texto>
        {children}
      </ScrollView>
    </Modal>
  );
}

type ModoEntrega = 'CHIP' | 'PELICULA' | 'quantidade';

function Entregar({ consultores, loja, aoFechar, aoFeito }: { consultores: { id: number; nome: string }[]; loja: number | null; aoFechar: () => void; aoFeito: (r: { mensagem: string }) => void }) {
  const [consultor, setConsultor] = useState<number | null>(null);
  const [modo, setModo] = useState<ModoEntrega>('CHIP');
  const [codigos, setCodigos] = useState('');
  const [descricao, setDescricao] = useState('');
  const [quantidade, setQuantidade] = useState('');
  const [observacao, setObservacao] = useState('');
  const entregar = useAcaoChips((c: EntregaChips) => rotinaAdm.chipsEntregar(c));
  const pronto = consultor !== null && (modo === 'quantidade' ? descricao.trim() && Number(quantidade) > 0 : codigos.trim());

  function enviar() {
    if (consultor === null) return;
    const corpo: EntregaChips = { loja, consultor, data: hojeIso(), observacao: observacao.trim() };
    if (modo === 'quantidade') Object.assign(corpo, { modo: 'quantidade', descricao: descricao.trim(), quantidade: Number(quantidade) });
    else Object.assign(corpo, { tipo: modo, codigos });
    entregar.mutate(corpo, {
      onSuccess: (r) => {
        aoFechar();
        aoFeito(r);
      },
      onError: (e) => Alert.alert('Não deu para entregar', mensagemDoErro(e)),
    });
  }

  return (
    <Folha titulo="Entregar a um consultor" aoFechar={aoFechar}>
      <Seletor rotulo="Consultor" placeholder="Quem recebeu" itens={consultores} valor={consultor} aoEscolher={setConsultor} />
      <Segmentado<ModoEntrega>
        opcoes={[
          { valor: 'CHIP', rotulo: 'Chip' },
          { valor: 'PELICULA', rotulo: 'Película' },
          { valor: 'quantidade', rotulo: 'Película (qtd.)' },
        ]}
        valor={modo}
        aoMudar={setModo}
      />
      {modo === 'quantidade' ? (
        <>
          <Campo rotulo="Produto" value={descricao} onChangeText={setDescricao} placeholder="Ex.: Película 3D iPhone 15" />
          <Campo rotulo="Quantidade" value={quantidade} onChangeText={(v) => setQuantidade(v.replace(/\D/g, '').slice(0, 4))} keyboardType="number-pad" />
        </>
      ) : (
        <Campo
          rotulo={modo === 'CHIP' ? 'ICCIDs (um por linha)' : 'Seriais (um por linha)'}
          value={codigos}
          onChangeText={setCodigos}
          multiline
          textAlignVertical="top"
          autoCapitalize="none"
          autoCorrect={false}
          style={{ minHeight: 110 }}
        />
      )}
      <Campo rotulo="Observação (opcional)" value={observacao} onChangeText={setObservacao} />
      <Botao titulo="Registrar entrega" icone="checkmark-outline" carregando={entregar.isPending} desativado={!pronto} onPress={enviar} />
    </Folha>
  );
}

function AcaoItem({
  item,
  inicial,
  consultores,
  resolucoes,
  loja,
  aoFechar,
  aoFeito,
}: {
  item: ItemChip;
  inicial: AcaoChips['acao'];
  consultores: { id: number; nome: string }[];
  resolucoes: { valor: string; nome: string }[];
  loja: number | null;
  aoFechar: () => void;
  aoFeito: (r: { mensagem: string }) => void;
}) {
  const divergente = item.situacao === 'DIVERGENTE';
  const [qual, setQual] = useState<AcaoChips['acao']>(inicial);
  const [para, setPara] = useState<number | null>(null);
  const [resolucao, setResolucao] = useState('');
  const [quantidade, setQuantidade] = useState(String(item.quantidade));
  const [observacao, setObservacao] = useState('');
  const fazer = useAcaoChips((a: AcaoChips) => rotinaAdm.chipsAcao(a));
  const porQuantidade = item.tipo === 'PELICULA' && !item.codigo;
  const opcoes: { valor: AcaoChips['acao']; rotulo: string }[] = divergente
    ? [{ valor: 'tratar', rotulo: 'Tratar' }]
    : [
        { valor: 'devolver', rotulo: 'Devolver' },
        { valor: 'transferir', rotulo: 'Transferir' },
        ...(porQuantidade ? [{ valor: 'baixar' as const, rotulo: 'Vendido' }] : []),
      ];
  const pronto = qual === 'tratar' ? resolucao && observacao.trim() : qual === 'transferir' ? para !== null : true;

  function enviar() {
    const corpo: AcaoChips = { loja, acao: qual, itens: [item.id], observacao: observacao.trim() };
    if (qual === 'transferir' && para !== null) corpo.para = para;
    if (qual === 'tratar') corpo.resolucao = resolucao;
    if (porQuantidade && qual !== 'tratar' && Number(quantidade) > 0) corpo.quantidade = Number(quantidade);
    fazer.mutate(corpo, {
      onSuccess: (r) => {
        aoFechar();
        aoFeito(r);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  }

  return (
    <Folha titulo={`${item.tipo_nome} ${item.codigo || item.descricao}`} aoFechar={aoFechar}>
      <Texto variante="legenda" tom="suave">
        {[item.consultor?.nome, item.situacao_nome, item.motivo_nome].filter(Boolean).join(' · ')}
      </Texto>
      {opcoes.length > 1 ? <Segmentado<AcaoChips['acao']> opcoes={opcoes} valor={qual} aoMudar={setQual} /> : null}
      {qual === 'tratar' ? (
        <View className="gap-2">
          {resolucoes.map((r) => (
            <Chip key={r.valor} rotulo={r.nome} ativo={resolucao === r.valor} onPress={() => setResolucao(r.valor)} />
          ))}
        </View>
      ) : null}
      {qual === 'transferir' ? (
        <Seletor rotulo="Para quem" placeholder="Escolha o consultor" itens={consultores.filter((c) => c.id !== item.consultor?.id)} valor={para} aoEscolher={setPara} />
      ) : null}
      {porQuantidade && qual !== 'tratar' ? (
        <Campo rotulo="Quantidade" value={quantidade} onChangeText={(v) => setQuantidade(v.replace(/\D/g, '').slice(0, 4))} keyboardType="number-pad" ajuda={`Tem ${item.quantidade}.`} />
      ) : null}
      <Campo
        rotulo={qual === 'tratar' ? 'O que foi feito (evidência)' : 'Observação (opcional)'}
        value={observacao}
        onChangeText={setObservacao}
        multiline
        textAlignVertical="top"
      />
      <Botao titulo="Confirmar" icone="checkmark-outline" carregando={fazer.isPending} desativado={!pronto} onPress={enviar} />
    </Folha>
  );
}
