import * as DocumentPicker from 'expo-document-picker';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Alternar, AvisoErro, Folha, MaisNoPortal } from '@/components/chamados/folha';
import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { Secao } from '@/components/modulos/vendas/pecas';
import { Botao, Campo, Cartao, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useImportarPrecos, useRecarregarPrecos } from '@/hooks/modulos/vendas_gestao';
import { mensagemDoErro } from '@/services/api';
import { gestao, type ImportarPrecos, type Planilha, type ResultadoImportacao } from '@/services/modulos/vendas_gestao';
import { dataHora } from '@/utils/formatar';

/**
 * /vendas/precos/importar/: sobe a planilha e mostra o que subiu e desceu. O popup do portal vem ligado, como na web.
 * O WhatsApp (só SUPERADMIN) nasce desligado; ligar traz os marcados da última vez, porque a lista salva é a mesma
 * que o aviso automático da tabela por e-mail usa.
 */
export default function ImportarTabela() {
  const q = useImportarPrecos();
  const d = q.data;
  const recarregar = useRecarregarPrecos();
  const [planilha, setPlanilha] = useState<Planilha | null>(null);
  const [popup, setPopup] = useState(true);
  const [avisar, setAvisar] = useState(false);
  const [pessoas, setPessoas] = useState<number[]>([]);
  const [grupos, setGrupos] = useState<string[]>([]);
  const [escolhendo, setEscolhendo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [feito, setFeito] = useState<{ mensagem: string; resultado: ResultadoImportacao | null } | null>(null);
  const destinos = avisar ? pessoas.length + grupos.length : 0;

  async function escolher() {
    const r = await DocumentPicker.getDocumentAsync({
      type: ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/vnd.ms-excel', 'application/octet-stream'],
      copyToCacheDirectory: true,
    });
    if (r.canceled || !r.assets[0]) return;
    setErro(null);
    setFeito(null);
    setPlanilha({ uri: r.assets[0].uri, name: r.assets[0].name, mimeType: r.assets[0].mimeType });
  }

  async function enviar() {
    if (!planilha) return;
    setEnviando(true);
    setErro(null);
    try {
      const r = await gestao.enviarPrecos(planilha, popup, d?.pode_avisar && avisar ? { pessoas, grupos } : null);
      setFeito(r);
      setPlanilha(null);
      setAvisar(false);
      recarregar();
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setEnviando(false);
    }
  }

  function confirmar() {
    Alert.alert('Importar a tabela?', [`Os preços passam a ser os de ${planilha?.name}.`, destinos ? `${destinos} ${destinos === 1 ? 'aviso sai' : 'avisos saem'} no WhatsApp.` : 'Ninguém é avisado no WhatsApp.', popup ? 'O aviso aparece no portal para as lojas.' : ''].filter(Boolean).join(' '), [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Importar', onPress: () => void enviar() },
    ]);
  }

  return (
    <TelaModulo titulo="Importar tabela" subtitulo="Tabela de preços" carregando={q.isPending} erro={q.isError && !d ? q.error : undefined} aoAtualizar={() => void q.refetch()} atualizando={q.isRefetching}>
      {d ? (
        <>
          <Cartao style={{ padding: 16, gap: 12 }}>
            {planilha ? (
              <View className="flex-row items-center gap-3">
                <Icone nome="document-outline" tamanho={22} cor={marca[500]} />
                <Texto variante="corpoForte" className="flex-1" numberOfLines={2}>
                  {planilha.name}
                </Texto>
              </View>
            ) : (
              <Texto variante="legenda" tom="suave">
                Planilha da tabela de preços em Excel, a mesma que a web recebe.
              </Texto>
            )}
            <Botao titulo={planilha ? 'Trocar a planilha' : 'Escolher a planilha'} variante="secundario" icone="document-attach-outline" onPress={() => void escolher()} />
            <Alternar rotulo="Mostrar aviso no portal" ajuda="Popup com o que mudou, para as lojas." valor={popup} aoMudar={setPopup} />
            {d.pode_avisar ? (
              <>
                <Alternar
                  rotulo="Avisar no WhatsApp"
                  ajuda="Você confere quem recebe antes de importar."
                  valor={avisar}
                  aoMudar={(v) => {
                    setAvisar(v);
                    if (!v) return;
                    if (!pessoas.length && !grupos.length) {
                      setPessoas((d.pessoas ?? []).filter((p) => p.escolhido && p.tem_telefone).map((p) => p.id));
                      setGrupos((d.grupos ?? []).filter((g) => g.escolhido).map((g) => `${g.id}|${g.nome}`));
                    }
                    setEscolhendo(true);
                  }}
                />
                {avisar ? <Botao titulo={`Para quem: ${pessoas.length} pessoas e ${grupos.length} grupos`} variante="fantasma" tamanho="sm" onPress={() => setEscolhendo(true)} /> : null}
              </>
            ) : null}
            <AvisoErro mensagem={erro} />
            <Botao titulo="Importar" icone="cloud-upload-outline" carregando={enviando} desativado={!planilha} onPress={confirmar} />
          </Cartao>

          {feito ? <Resultado {...feito} /> : null}

          {d.email ? (
            <>
              <Secao titulo="Tabela pelo e-mail" icone="mail-outline">
                <LinhaValor rotulo="Situação" valor={!d.email.configurado ? 'Não configurada' : d.email.ativo ? 'Ligada' : 'Desligada'} />
                {d.email.ultima_busca ? <LinhaValor rotulo="Última busca" valor={d.email.ultima_busca} /> : null}
                {d.email.detalhe ? (
                  <Texto variante="legenda" tom="suave" className="pb-2">
                    {d.email.detalhe}
                  </Texto>
                ) : null}
              </Secao>
              <MaisNoPortal titulo="Configuração" itens={[{ rotulo: 'Configurar a caixa de e-mail', caminho: '/vendas/precos/importar/', icone: 'settings-outline' }]} />
            </>
          ) : null}

          <Secao titulo="Últimas importações" icone="time-outline">
            {d.importacoes.map((i) => (
              <View key={i.id} className="gap-1 py-3">
                <Texto variante="corpoForte" numberOfLines={2}>
                  {i.arquivo || i.origem}
                </Texto>
                <Texto variante="legenda" tom="fraco">
                  {[dataHora(i.quando), i.por, i.origem].filter(Boolean).join(' · ')}
                </Texto>
                {i.erro ? (
                  <Texto variante="legenda" tom="perigo">
                    {i.erro}
                  </Texto>
                ) : (
                  <Texto variante="legenda" tom="suave">
                    {`${i.incluidos} novos · ${i.alterados} alterados · ${i.sem_mudanca} iguais · ${i.removidos} removidos${i.rejeitados ? ` · ${i.rejeitados} rejeitados` : ''}`}
                  </Texto>
                )}
              </View>
            ))}
            {d.importacoes.length ? null : <EstadoVazio icone="cloud-upload-outline" titulo="Nenhuma importação ainda" />}
          </Secao>
          {d.pode_avisar ? <Destinatarios aberta={escolhendo} d={d} pessoas={pessoas} grupos={grupos} setPessoas={setPessoas} setGrupos={setGrupos} aoFechar={() => setEscolhendo(false)} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

const alternar = <T,>(lista: T[], x: T) => (lista.includes(x) ? lista.filter((i) => i !== x) : [...lista, x]);

function Destinatarios({ aberta, d, pessoas, grupos, setPessoas, setGrupos, aoFechar }: { aberta: boolean; d: ImportarPrecos; pessoas: number[]; grupos: string[]; setPessoas: (l: number[]) => void; setGrupos: (l: string[]) => void; aoFechar: () => void }) {
  const [busca, setBusca] = useState('');
  const t = busca.trim().toLowerCase();
  const gente = (d.pessoas ?? []).filter((p) => p.tem_telefone && (pessoas.includes(p.id) || !t || `${p.nome} ${p.loja ?? ''}`.toLowerCase().includes(t)));
  return (
    <Folha aberta={aberta} aoFechar={aoFechar} titulo="Avisar no WhatsApp" subtitulo="A escolha fica lembrada, inclusive para a tabela que chega por e-mail." acao={{ titulo: `Usar ${pessoas.length + grupos.length} marcados`, onPress: aoFechar }}>
      {d.grupos?.length ? <Texto variante="rotulo">Grupos</Texto> : null}
      {d.grupos_erro ? (
        <Texto variante="legenda" tom="perigo">
          {d.grupos_erro}
        </Texto>
      ) : null}
      {(d.grupos ?? []).map((g) => {
        const chave = `${g.id}|${g.nome}`;
        return <Alternar key={g.id} rotulo={g.nome} valor={grupos.includes(chave)} aoMudar={() => setGrupos(alternar(grupos, chave))} />;
      })}
      <Texto variante="rotulo">Pessoas</Texto>
      <Campo icone="search" placeholder="Nome ou loja" value={busca} onChangeText={setBusca} autoCorrect={false} />
      {gente.slice(0, 40).map((p) => (
        <Alternar key={p.id} rotulo={p.nome} ajuda={p.loja ?? undefined} valor={pessoas.includes(p.id)} aoMudar={() => setPessoas(alternar(pessoas, p.id))} />
      ))}
      {gente.length > 40 ? (
        <Texto variante="legenda" tom="fraco">
          {`Mais ${gente.length - 40}: use a busca.`}
        </Texto>
      ) : null}
    </Folha>
  );
}

function Resultado({ mensagem, resultado }: { mensagem: string; resultado: ResultadoImportacao | null }) {
  const v = resultado?.variacao;
  return (
    <Secao titulo="Resultado" icone="checkmark-circle-outline">
      <View className="gap-3 py-2">
        <Texto variante="corpoForte">{mensagem}</Texto>
        {v ? (
          <>
            <View className="flex-row flex-wrap gap-2">
              <Selo texto={`${v.contagens.subiram} subiram`} cor={estado.perigo} ponto={false} />
              <Selo texto={`${v.contagens.diminuiram} baixaram`} cor={estado.sucesso} ponto={false} />
              <Selo texto={`${v.contagens.novos} novos`} cor={estado.info} ponto={false} />
              <Selo texto={`${v.contagens.removidos} removidos`} cor="#6B7280" ponto={false} />
            </View>
            <Mudancas titulo="Subiram" itens={v.subiram} />
            <Mudancas titulo="Baixaram" itens={v.diminuiram} />
            <Nomes titulo="Novos" itens={v.novos} />
            <Nomes titulo="Removidos" itens={v.removidos} />
          </>
        ) : null}
        {(resultado?.envios ?? []).map((e) => (
          <View key={String(e.id)} className="flex-row items-center gap-2">
            <Icone nome={e.status === 'enviado' ? 'checkmark-circle' : 'alert-circle'} tamanho={16} cor={e.status === 'enviado' ? estado.sucesso : estado.perigo} />
            <Texto variante="legenda" className="flex-1">{`${e.nome}${e.detalhe ? `: ${e.detalhe}` : ''}`}</Texto>
          </View>
        ))}
        <AvisoErro mensagem={resultado?.erro_aviso || resultado?.erro_popup} />
      </View>
    </Secao>
  );
}

const CABEM = 30;

function Mudancas({ titulo, itens }: { titulo: string; itens: { nome: string; mudancas: { coluna: string; de: string; para: string; pct: string }[] }[] }) {
  if (!itens.length) return null;
  return (
    <View className="gap-2">
      <Texto variante="rotulo">{titulo}</Texto>
      {itens.slice(0, CABEM).map((i, k) => (
        <View key={k}>
          <Texto variante="legenda">{i.nome}</Texto>
          {i.mudancas.map((m, j) => (
            <Texto key={j} variante="legenda" tom="suave">{`${m.coluna}: ${m.de} → ${m.para} (${m.pct})`}</Texto>
          ))}
        </View>
      ))}
      <Sobra n={itens.length - CABEM} />
    </View>
  );
}

function Nomes({ titulo, itens }: { titulo: string; itens: { nome: string; preco: string }[] }) {
  if (!itens.length) return null;
  return (
    <View className="gap-1">
      <Texto variante="rotulo">{titulo}</Texto>
      {itens.slice(0, CABEM).map((i, k) => (
        <Texto key={k} variante="legenda" tom="suave">
          {[i.nome, i.preco].filter(Boolean).join(' · ')}
        </Texto>
      ))}
      <Sobra n={itens.length - CABEM} />
    </View>
  );
}

const Sobra = ({ n }: { n: number }) =>
  n > 0 ? (
    <Texto variante="legenda" tom="fraco">
      {`e mais ${n}`}
    </Texto>
  ) : null;
