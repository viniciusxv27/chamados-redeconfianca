/**
 * Peças do módulo Fibras: cores das categorias (as da lista da web), cartão da venda, seção, linhas de
 * detalhe, datas DD/MM/AAAA ↔ ISO e o "baixar e compartilhar" das exportações (sem navegador).
 */
import * as Clipboard from 'expo-clipboard';
import { File, Paths } from 'expo-file-system';
import { type Href, router } from 'expo-router';
import * as Sharing from 'expo-sharing';
import { type ReactNode, useState } from 'react';
import { Alert, Platform, View } from 'react-native';

import { Botao, Campo, Cartao, Chip, Icone, type NomeIcone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { fibras, type VendaFibra } from '@/services/modulos/fibras';
import { reais } from '@/utils/dinheiro';
import { comAlfa } from '@/utils/formatar';

export const COR_FIBRAS = '#7C3AED';

/** Cor de cada categoria (status + "Não localizado"), como as pílulas do /fibras/. */
export function corDaCategoria(chave: string) {
  if (chave === 'instalado') return estado.sucesso;
  if (chave === 'cancelado') return estado.perigo;
  if (chave === 'agendado') return estado.info;
  if (chave === 'problema') return '#DC2626';
  if (chave === 'nao_localizado') return '#6B7280';
  if (chave === 'pendente') return '#B45309';
  if (chave.startsWith('pendente')) return estado.alerta;
  return marca[500];
}

export function irParaVenda(id: number) {
  router.push({ pathname: '/modulo/fibras/venda/[id]', params: { id: String(id) } } as unknown as Href);
}

export function irPara(caminho: string, params?: Record<string, string>) {
  router.push((params ? { pathname: caminho, params } : caminho) as unknown as Href);
}

/** "2026-12-15" → "15/12/2026". */
export function dataBr(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return a && m && d ? `${d}/${m}/${a}` : '';
}

/** "15/12/2026" → "2026-12-15" (ou '' se incompleta). */
export function isoDeBr(br: string) {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(br.trim());
  return m ? `${m[3]}-${m[2]}-${m[1]}` : '';
}

export function mascaraData(v: string) {
  const d = v.replace(/\D/g, '').slice(0, 8);
  if (d.length <= 2) return d;
  if (d.length <= 4) return `${d.slice(0, 2)}/${d.slice(2)}`;
  return `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}`;
}

export function isoHoje() {
  const h = new Date();
  return `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, '0')}-${String(h.getDate()).padStart(2, '0')}`;
}

/** Data digitada com máscara DD/MM/AAAA. */
export function CampoDataBr({ rotulo, valor, aoMudar, erro, ajuda }: { rotulo: string; valor: string; aoMudar: (v: string) => void; erro?: string | null; ajuda?: string }) {
  return (
    <Campo
      rotulo={rotulo}
      icone="calendar-outline"
      placeholder="DD/MM/AAAA"
      keyboardType="number-pad"
      maxLength={10}
      value={valor}
      onChangeText={(v) => aoMudar(mascaraData(v))}
      erro={erro}
      ajuda={ajuda}
    />
  );
}

/** Título de bloco com ícone e o conteúdo num cartão. */
export function Secao({ titulo, icone, direita, children, semCartao }: { titulo: string; icone: NomeIcone; direita?: ReactNode; children: ReactNode; semCartao?: boolean }) {
  const cores = useCores();
  return (
    <View className="gap-2">
      <View className="flex-row items-center gap-2 px-1">
        <Icone nome={icone} tamanho={16} cor={cores.texto3} />
        <Texto variante="rotulo" tom="fraco" className="flex-1">
          {titulo}
        </Texto>
        {direita}
      </View>
      {semCartao ? children : <Cartao style={{ paddingHorizontal: 16, paddingVertical: 10, gap: 8 }}>{children}</Cartao>}
    </View>
  );
}

/** Rótulo pequeno em cima, valor embaixo (some quando não há valor). */
export function Dado({ rotulo, valor, mono }: { rotulo: string; valor: string | number | null | undefined; mono?: boolean }) {
  if (valor === null || valor === undefined || valor === '') return null;
  return (
    <View style={{ gap: 2, paddingVertical: 4 }}>
      <Texto variante="rotulo" tom="fraco">
        {rotulo}
      </Texto>
      <Texto variante="corpo" selectable style={mono ? { fontVariant: ['tabular-nums'] } : undefined}>
        {String(valor)}
      </Texto>
    </View>
  );
}

/** Aviso colorido (manual, alerta do "Pendente" antigo, erro de uma ação). */
export function Aviso({ texto, cor = estado.alerta, icone = 'information-circle-outline' }: { texto: string; cor?: string; icone?: NomeIcone }) {
  return (
    <View style={{ flexDirection: 'row', gap: 10, padding: 12, borderRadius: 12, backgroundColor: comAlfa(cor, 0.1), alignItems: 'flex-start' }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <Texto variante="legenda" className="flex-1">
        {texto}
      </Texto>
    </View>
  );
}

export function SeloCategoria({ venda }: { venda: Pick<VendaFibra, 'categoria' | 'status' | 'status_rotulo' | 'nao_localizado'> }) {
  return venda.nao_localizado ? <Selo texto="Não localizado" cor={corDaCategoria('nao_localizado')} /> : <Selo texto={venda.status_rotulo} cor={corDaCategoria(venda.status)} />;
}

/**
 * Data de agendamento na própria linha (/fibras/ desde 08/12/2026: coluna logo depois do Status, editável —
 * o cliente troca a data). Quem não pode mudar o status só vê a data. Grava pela mesma view da ficha.
 */
function AgendaNaLinha({ venda, podeMudar, aoGravar }: { venda: VendaFibra; podeMudar: boolean; aoGravar?: () => void }) {
  const cores = useCores();
  const [aberto, setAberto] = useState(false);
  const [valor, setValor] = useState(dataBr(venda.agendamento));
  const [gravando, setGravando] = useState(false);
  const [aviso, setAviso] = useState<{ ok: boolean; texto: string } | null>(null);
  const iso = isoDeBr(valor);
  const invalida = Boolean(valor) && (!iso || Number(iso.slice(0, 4)) < 2000 || Number(iso.slice(0, 4)) > 2100);
  const texto = `Data de agendamento: ${dataBr(venda.agendamento) || '—'}${venda.agendamento_manual ? ' (à mão)' : ''}`;

  async function gravar() {
    if (invalida) return;
    setGravando(true);
    try {
      await fibras.mudarAgendamento(venda.id, iso);
      setAviso({ ok: true, texto: 'Salvo' });
      setAberto(false);
      aoGravar?.();
    } catch (e) {
      setAviso({ ok: false, texto: `Não salvou: ${mensagemDoErro(e)}` });
    } finally {
      setGravando(false);
    }
  }

  if (!podeMudar) {
    return (
      <Texto variante="legenda" tom="fraco">
        {texto}
      </Texto>
    );
  }
  return (
    <View className="gap-2">
      <Pressionavel
        onPress={() => {
          setValor(dataBr(venda.agendamento));
          setAviso(null);
          setAberto(!aberto);
        }}
        accessibilityLabel={`Mudar a data de agendamento da venda ${venda.venda}`}
        style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start' }}
      >
        <Icone nome="calendar-outline" tamanho={14} cor={estado.info} />
        <Texto variante="legenda" style={{ color: estado.info }}>
          {texto}
        </Texto>
        <Icone nome={aberto ? 'chevron-up' : 'create-outline'} tamanho={14} cor={cores.texto3} />
      </Pressionavel>
      {aberto ? (
        <View className="gap-2">
          <CampoDataBr rotulo="Data de agendamento" valor={valor} aoMudar={setValor} erro={invalida ? 'Data inválida ou incompleta (entre 2000 e 2100).' : null} ajuda="O cliente trocou a data? Mude aqui. Vazio limpa." />
          <View className="flex-row gap-2">
            <Botao titulo="Salvar" icone="checkmark-outline" tamanho="sm" carregando={gravando} desativado={invalida || (iso || null) === (venda.agendamento || null)} onPress={() => void gravar()} />
            <Botao titulo="Cancelar" variante="secundario" tamanho="sm" desativado={gravando} onPress={() => setAberto(false)} />
          </View>
        </View>
      ) : null}
      {aviso ? (
        <Texto variante="legenda" style={{ color: aviso.ok ? estado.sucesso : estado.perigo }}>
          {aviso.texto}
        </Texto>
      ) : null}
    </View>
  );
}

/** CPF só com os números e o botão de copiar (/fibras/ desde 08/12/2026). */
function CpfCopiar({ cpf }: { cpf: string }) {
  const [copiado, setCopiado] = useState(false);
  return (
    <Pressionavel
      onPress={() => {
        void Clipboard.setStringAsync(cpf).then(() => {
          setCopiado(true);
          setTimeout(() => setCopiado(false), 2000);
        });
      }}
      accessibilityLabel={`Copiar CPF ${cpf}`}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 6, alignSelf: 'flex-start' }}
    >
      <Texto variante="legenda" tom="fraco">
        {`CPF ${cpf}`}
      </Texto>
      <Icone nome={copiado ? 'checkmark-outline' : 'copy-outline'} tamanho={14} cor={copiado ? estado.sucesso : marca[500]} />
      {copiado ? (
        <Texto variante="legenda" style={{ color: estado.sucesso }}>
          Copiado
        </Texto>
      ) : null}
    </Pressionavel>
  );
}

/** Uma linha da lista do /fibras/ em cartão: cliente, venda/ORDEM, valor, categoria, marcas e o "Por quê". */
export function CartaoVendaFibra({ venda, podeMudarAgenda = false, aoGravar }: { venda: VendaFibra; podeMudarAgenda?: boolean; aoGravar?: () => void }) {
  const cores = useCores();
  return (
    <Cartao onPress={() => irParaVenda(venda.id)} acessibilidade={`Venda ${venda.venda} de ${venda.cliente || 'cliente'}`} style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-start gap-3">
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={1}>
            {venda.cliente || 'Cliente sem nome'}
          </Texto>
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {`Venda ${venda.venda}${venda.ordem ? ` · ORDEM ${venda.ordem}` : ''}`}
          </Texto>
        </View>
        <Texto variante="corpoForte">{reais(venda.valor)}</Texto>
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <SeloCategoria venda={venda} />
        {venda.status_manual ? <Selo texto="Status à mão" cor={COR_FIBRAS} /> : null}
        {venda.assertividade && venda.ordem ? <Selo texto={venda.assertividade} cor={venda.assertividade === 'Alta' ? estado.sucesso : venda.assertividade === 'Manual' ? COR_FIBRAS : estado.alerta} ponto={false} /> : null}
        {venda.b2b ? <Selo texto="B2B" cor="#9333EA" ponto={false} /> : null}
        {venda.endereco_divergente ? <Selo texto="Endereço" cor={estado.perigo} ponto={false} /> : null}
        {venda.pendente_antigo ? <Selo texto="Reclassificar" cor="#B45309" /> : null}
        {venda.nova_resposta ? <Selo texto="Nova resposta" cor="#4F46E5" /> : null}
      </View>
      <AgendaNaLinha venda={venda} podeMudar={podeMudarAgenda} aoGravar={aoGravar} />
      {venda.cpf ? <CpfCopiar cpf={venda.cpf} /> : null}
      <Texto variante="legenda" tom="suave" numberOfLines={1}>
        {[venda.vendedor, venda.pdv, dataBr(venda.data)].filter(Boolean).join(' · ')}
      </Texto>
      {venda.porque ? (
        <Texto variante="legenda" style={{ color: cores.texto2 }} numberOfLines={3}>
          {venda.porque}
        </Texto>
      ) : null}
    </Cartao>
  );
}

/** Lista de chips de uma escolha só (o "select" das telas). */
export function Escolha<T extends string>({ opcoes, valor, aoMudar }: { opcoes: { valor: T; rotulo: string }[]; valor: T; aoMudar: (v: T) => void }) {
  return (
    <View className="flex-row flex-wrap gap-2">
      {opcoes.map((o) => (
        <Chip key={o.valor} rotulo={o.rotulo} ativo={o.valor === valor} onPress={() => aoMudar(o.valor)} />
      ))}
    </View>
  );
}

type Exportacao = Parameters<typeof fibras.linkExportacao>[0];

/** Baixa a planilha da web (link assinado de 5 min) e abre o compartilhar do celular. Nada vai ao navegador. */
export async function exportar(params: Exportacao, titulo = 'Exportação de Fibras') {
  if (Platform.OS === 'web') {
    Alert.alert('Exportar', 'Baixar o arquivo funciona no app do celular.');
    return;
  }
  try {
    if (!(await Sharing.isAvailableAsync())) {
      Alert.alert('Não deu para exportar', 'Este aparelho não tem como compartilhar o arquivo.');
      return;
    }
    const { url, nome } = await fibras.linkExportacao(params);
    const destino = new File(Paths.cache, nome.replace(/[^\w.\- ]+/g, '_') || 'fibras.xlsx');
    if (destino.exists) destino.delete();
    const local = await File.downloadFileAsync(url, destino);
    const csv = nome.toLowerCase().endsWith('.csv');
    await Sharing.shareAsync(local.uri, {
      mimeType: csv ? 'text/csv' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      UTI: csv ? 'public.comma-separated-values-text' : 'org.openxmlformats.spreadsheetml.sheet',
      dialogTitle: titulo,
    });
  } catch (e) {
    Alert.alert('Não deu para exportar', mensagemDoErro(e));
  }
}

/** Atalho em cartão (ícone + título + detalhe). */
export function Atalho({ icone, cor = COR_FIBRAS, titulo, detalhe, aoTocar }: { icone: NomeIcone; cor?: string; titulo: string; detalhe?: string; aoTocar: () => void }) {
  return (
    <Cartao onPress={aoTocar} acessibilidade={titulo} style={{ flexBasis: '47%', flexGrow: 1, padding: 14, gap: 8 }}>
      <View style={{ width: 36, height: 36, borderRadius: 12, backgroundColor: comAlfa(cor, 0.14), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={icone} tamanho={19} cor={cor} />
      </View>
      <View className="gap-0.5">
        <Texto variante="corpoForte" numberOfLines={1}>
          {titulo}
        </Texto>
        {detalhe ? (
          <Texto variante="legenda" tom="fraco" numberOfLines={2}>
            {detalhe}
          </Texto>
        ) : null}
      </View>
    </Cartao>
  );
}

/** Tabela simples com rolagem lateral (bases da validação, sugestões de ORDEM). */
export function Tabela({ colunas, linhas, max = 60 }: { colunas: string[]; linhas: (string | number | boolean | null)[][]; max?: number }) {
  const cores = useCores();
  if (!colunas.length) return <Texto tom="fraco">Sem linhas.</Texto>;
  const larg = 140;
  return (
    <View>
      <View style={{ flexDirection: 'row', borderBottomWidth: 1, borderBottomColor: cores.borda }}>
        {colunas.map((c) => (
          <Texto key={c} variante="rotulo" tom="fraco" style={{ width: larg, paddingVertical: 6, paddingRight: 8 }} numberOfLines={2}>
            {c}
          </Texto>
        ))}
      </View>
      {linhas.slice(0, max).map((l, i) => (
        <View key={i} style={{ flexDirection: 'row', borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
          {l.map((v, j) => (
            <Texto key={j} variante="legenda" style={{ width: larg, paddingVertical: 6, paddingRight: 8 }} numberOfLines={3} selectable>
              {v === null || v === undefined ? '' : String(v)}
            </Texto>
          ))}
        </View>
      ))}
    </View>
  );
}
