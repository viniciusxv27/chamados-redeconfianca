import { isAxiosError } from 'axios';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Aviso, CampoData, dataBR, Folha, isoDaData, Secao, SeletorOpcao } from '@/components/modulos/cartoes/pecas';
import { abrirArquivo, LinhaValor, mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { Anexos } from '@/components/modulos/orcamentos_compras/anexos';
import { CampoDinheiro, dinheiroNoCampo } from '@/components/modulos/orcamentos_compras/pecas';
import { COR_ETAPA, corDoPrazo, ROSA_RESCISAO } from '@/components/modulos/rescisoes/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Icone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoRescisao, useRescisao } from '@/hooks/modulos/rescisoes';
import type { ArquivoLocal } from '@/services/modulos/orcamentos_compras';
import type { AcaoRescisao, Rescisao } from '@/services/modulos/rescisoes';
import { reais } from '@/utils/dinheiro';
import { dataHora, tamanhoArquivo } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

// Os tipos e o limite de rescisoes/servicos.py (EXTENSOES e TAMANHO_MAXIMO); o servidor confere de novo.
const EXTENSOES = ['.pdf', '.jpg', '.jpeg', '.png', '.webp', '.doc', '.docx', '.xls', '.xlsx', '.xml', '.txt'];
const MAX_MB = 15;

/** Ficha da rescisão (/rescisoes/<id>/): prazos, dados, documentos, etapas e linha do tempo. */
export default function FichaRescisao() {
  const { id: bruto } = useLocalSearchParams<{ id: string }>();
  const id = Number(bruto) || 0;
  const { data: r, isPending, error, refetch, isRefetching } = useRescisao(id);
  // Deixou de poder ver: a ficha guardada sai da tela. Queda de rede, não: o que está aberto continua.
  const semAcesso = isAxiosError(error) && [403, 404].includes(error.response?.status ?? 0);
  const visivel = semAcesso ? undefined : r;
  return (
    <TelaModulo
      titulo={visivel?.nome ?? 'Rescisão'}
      subtitulo={`Rescisão #${id}`}
      carregando={isPending}
      erro={visivel ? undefined : error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      esqueleto="detalhe"
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(`/rescisoes/${id}/`, `Rescisão #${id}`)} />}>
      {visivel ? <Ficha r={visivel} /> : null}
    </TelaModulo>
  );
}

type Motivo = 'devolver' | 'cancelar' | 'reabrir';
const MOTIVOS: Record<Motivo, { titulo: string; rotulo: string; botao: string; minimo: number }> = {
  devolver: { titulo: 'Devolver ao DP', rotulo: 'O que precisa ser corrigido?', botao: 'Devolver ao DP', minimo: 5 },
  cancelar: { titulo: 'Cancelar a rescisão', rotulo: 'Motivo', botao: 'Cancelar rescisão', minimo: 5 },
  reabrir: { titulo: 'Reabrir', rotulo: 'Motivo (opcional)', botao: 'Reabrir', minimo: 0 },
};

function Ficha({ r }: { r: Rescisao }) {
  const acao = useAcaoRescisao(r.id);
  const [folha, setFolha] = useState<'' | 'pagar' | 'anexar' | Motivo>('');
  const [motivo, setMotivo] = useState('');
  const [texto, setTexto] = useState('');
  const { pode, dados } = r;
  const devolvida = r.status === 'DEVOLVIDA';

  function agir(a: AcaoRescisao, depois?: () => void) {
    acao.mutate(a, {
      onSuccess: (x) => {
        setFolha('');
        depois?.();
        Alert.alert('Pronto', x.mensagem);
        // Contas a Pagar devolveu: a rescisão saiu da visão dele, como na web.
        if (!x.rescisao) router.replace('/modulo/rescisoes' as Href);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  }
  const confirmar = (titulo: string, mensagem: string, botao: string, a: AcaoRescisao) => Alert.alert(titulo, mensagem, [{ text: 'Voltar', style: 'cancel' }, { text: botao, onPress: () => agir(a) }]);
  const abrirMotivo = (m: Motivo) => (setMotivo(''), setFolha(m));
  const pedeMotivo = folha === 'devolver' || folha === 'cancelar' || folha === 'reabrir' ? folha : null;

  return (
    <>
      <Cartao style={{ padding: 16, gap: 10 }}>
        <Selo texto={r.status_nome} cor={COR_ETAPA[r.status] ?? estado.info} />
        <Texto variante="legenda" tom="suave">
          {`${r.filial} · ${r.motivo_nome} · ${r.aviso_nome}`}
        </Texto>
        {pode.enviar ? (
          <Botao titulo={`${devolvida ? 'Reenviar' : 'Enviar'} para aprovação`} icone="paper-plane-outline" desativado={r.travando.length > 0} carregando={acao.isPending} onPress={() => confirmar('Enviar para aprovação?', 'Os gestores são avisados para conferir.', 'Enviar', { acao: 'enviar' })} />
        ) : null}
        {pode.aprovar ? <Botao titulo="Aprovar" icone="checkmark-circle-outline" carregando={acao.isPending} onPress={() => confirmar('Aprovar a rescisão?', `${r.nome} · ${reais(dados.valor_liquido)}`, 'Aprovar', { acao: 'aprovar' })} /> : null}
        {pode.pagar ? <Botao titulo="Registrar o pagamento" icone="cash-outline" onPress={() => setFolha('pagar')} /> : null}
        {pode.encerrar ? <Botao titulo="Encerrar" icone="lock-closed-outline" desativado={r.travando.length > 0} carregando={acao.isPending} onPress={() => confirmar('Encerrar a rescisão?', 'Os documentos finais estão completos.', 'Encerrar', { acao: 'encerrar' })} /> : null}
        {pode.editar ? <Botao titulo="Editar" icone="create-outline" variante="secundario" onPress={() => router.push(`/modulo/rescisoes/form?id=${r.id}` as Href)} /> : null}
        {pode.devolver ? <Botao titulo="Devolver para correção" icone="arrow-undo-outline" variante="secundario" onPress={() => abrirMotivo('devolver')} /> : null}
      </Cartao>

      {r.devolucao ? <Aviso cor={estado.perigo} texto={`Devolvida para correção: ${r.devolucao}`} /> : null}
      {r.multa_477 ? <Aviso cor={estado.perigo} texto={`Pago depois do prazo legal (${dataBR(r.prazo_pagamento)}): cabe a multa do art. 477 §8º da CLT (um salário).`} /> : null}
      {r.travando.length ? (
        <Aviso texto={`O que está travando${r.travando_com ? ` — com ${r.travando_com}` : ''}:\n${r.travando.map((p) => `• ${p}`).join('\n')}`} />
      ) : r.aberta ? (
        <Aviso cor={estado.sucesso} texto={`Tudo pronto para o próximo passo${r.travando_com ? ` (${r.travando_com})` : ''}.`} />
      ) : null}

      <Secao titulo="Prazos">
        <Cartao style={{ padding: 16, gap: 14 }}>
          {r.prazos.map((p) => (
            <View key={p.chave} className="flex-row items-start gap-3">
              <Icone nome={p.cumprido ? 'checkmark-circle' : p.situacao === 'vencido' ? 'alert-circle' : 'time-outline'} tamanho={20} cor={corDoPrazo(p)} />
              <View className="flex-1">
                <Texto variante={p.da_etapa ? 'corpoForte' : 'corpo'}>{`${p.rotulo}: ${dataBR(p.data)}`}</Texto>
                <Texto variante="legenda" tom="fraco">
                  {[p.cumprido ? 'cumprido' : r.aberta ? p.texto : '', p.base_legal].filter(Boolean).join(' · ')}
                </Texto>
              </View>
            </View>
          ))}
          <Texto variante="legenda" tom="suave">
            {r.aviso.dias
              ? `Aviso prévio: ${r.aviso.dias} dias (${r.aviso.anos_casa} ano${r.aviso.anos_casa === 1 ? '' : 's'} de casa — Lei 12.506/2011)${r.aviso.projecao ? `; projeção até ${dataBR(r.aviso.projecao)}` : ''}.`
              : 'Sem aviso prévio devido neste motivo/tipo de aviso.'}
          </Texto>
          <Texto variante="legenda" tom="fraco">
            {`Prazo legal em fim de semana ou feriado nacional ${r.regras.antecipar_dia_util ? 'é antecipado para o dia útil anterior' : 'não é ajustado'}.`}
          </Texto>
        </Cartao>
      </Secao>

      <Secao titulo="Dados">
        <Cartao style={{ padding: 16, gap: 8 }}>
          <LinhaValor rotulo="Valor líquido" valor={reais(dados.valor_liquido)} destaque />
          <LinhaValor rotulo="Forma" valor={dados.forma} />
          <View>
            <Texto variante="legenda" tom="suave">
              Dados para o pagamento
            </Texto>
            <Texto selectable>{dados.dados_pagamento || '—'}</Texto>
          </View>
          {dados.pago_em ? <LinhaValor rotulo="Pago em" valor={`${dataBR(dados.pago_em)}${dados.valor_pago === null ? '' : ` · ${reais(dados.valor_pago)}`}`} cor={estado.sucesso} /> : null}
          <LinhaValor rotulo="CPF" valor={dados.cpf || '—'} />
          <LinhaValor rotulo="Cargo" valor={dados.cargo || '—'} />
          <LinhaValor rotulo="Admissão" valor={dataBR(dados.admissao) || '—'} />
          {dados.salario === undefined ? null : <LinhaValor rotulo="Salário" valor={reais(dados.salario)} />}
          <LinhaValor rotulo="Desligamento" valor={dataBR(r.desligamento)} />
          <LinhaValor rotulo="Data do aviso" valor={dataBR(dados.data_aviso) || '—'} />
          <LinhaValor rotulo="Empresa" valor={dados.empresa || '—'} />
          <LinhaValor rotulo="CNPJ da filial" valor={dados.cnpj_filial || '—'} />
          {dados.pedido_acess ? <LinhaValor rotulo="Origem" valor={`Pedido do Acess #${dados.pedido_acess}`} /> : null}
          {dados.observacao ? <Texto selectable>{dados.observacao}</Texto> : null}
        </Cartao>
      </Secao>

      <Secao titulo="Documentos">
        <Cartao style={{ padding: 16, gap: 12 }}>
          <Exigidos titulo="Exigidos para enviar à aprovação" itens={r.exigidos.envio} />
          <Exigidos titulo="Exigidos para encerrar" itens={r.exigidos.encerramento} />
        </Cartao>
        {r.documentos.map((d) => (
          <Cartao key={d.id} onPress={() => void abrirArquivo(d.url, d.nome)} style={{ padding: 14 }} acessibilidade={`Abrir ${d.tipo_nome}, ${d.nome}`}>
            <View className="flex-row items-center gap-3">
              <Icone nome="document-text-outline" tamanho={20} cor={ROSA_RESCISAO} />
              <View className="flex-1">
                <Texto variante="corpoForte">{d.tipo_nome}</Texto>
                <Texto variante="legenda" tom="suave" numberOfLines={1}>
                  {d.nome}
                </Texto>
                <Texto variante="legenda" tom="fraco">
                  {[d.por, dataHora(d.em), d.tamanho ? tamanhoArquivo(d.tamanho) : ''].filter(Boolean).join(' · ')}
                </Texto>
              </View>
              {d.pode_tirar ? (
                <BotaoIcone icone="trash-outline" rotulo={`Tirar ${d.nome}`} onPress={() => confirmar('Tirar este documento?', 'Ele continua no histórico.', 'Tirar', { acao: 'remover_doc', documento: d.id })} />
              ) : null}
            </View>
          </Cartao>
        ))}
        {r.documentos.length ? null : (
          <Texto variante="legenda" tom="fraco">
            Nenhum documento ainda.
          </Texto>
        )}
        {pode.anexar ? <Botao titulo="Anexar documento" icone="attach-outline" variante="secundario" onPress={() => setFolha('anexar')} /> : null}
      </Secao>

      {r.status === 'APROVACAO' ? (
        <Secao titulo={`Aprovações (${r.aprovacoes.feitas.length}/${r.aprovacoes.necessarias})`}>
          <Cartao style={{ padding: 16, gap: 6 }}>
            {r.aprovacoes.feitas.map((a, i) => (
              <Texto key={i}>{`${a.por} · ${dataHora(a.em)}`}</Texto>
            ))}
            {r.aprovacoes.feitas.length ? null : <Texto tom="fraco">Nenhuma ainda.</Texto>}
          </Cartao>
        </Secao>
      ) : null}

      <Secao titulo="Linha do tempo">
        <Cartao style={{ padding: 16, gap: 14 }}>
          <Campo rotulo="Comentário" multiline value={texto} onChangeText={setTexto} placeholder="Escreva uma observação…" />
          <Botao titulo="Comentar" variante="secundario" tamanho="sm" desativado={!texto.trim()} carregando={acao.isPending} onPress={() => agir({ acao: 'comentar', texto: texto.trim() }, () => setTexto(''))} />
          {r.eventos.map((e) => (
            <View key={e.id}>
              <Texto variante="corpoForte">{`${e.acao_nome}${e.para ? ` → ${e.para}` : ''}`}</Texto>
              {e.texto ? <Texto variante="legenda">{e.texto}</Texto> : null}
              <Texto variante="legenda" tom="fraco">
                {`${e.por ?? 'sistema'} · ${dataHora(e.em)}`}
              </Texto>
            </View>
          ))}
        </Cartao>
      </Secao>

      {pode.reabrir ? <Botao titulo="Reabrir" icone="lock-open-outline" variante="secundario" onPress={() => abrirMotivo('reabrir')} /> : null}
      {pode.cancelar ? <Botao titulo="Cancelar a rescisão" icone="close-circle-outline" variante="perigo" onPress={() => abrirMotivo('cancelar')} /> : null}

      <Folha aberta={folha === 'pagar'} titulo="Registrar o pagamento" aoFechar={() => setFolha('')}>
        <Pagar r={r} enviando={acao.isPending} aoPagar={agir} />
      </Folha>
      <Folha aberta={folha === 'anexar'} titulo="Anexar documento" aoFechar={() => setFolha('')}>
        <Anexar r={r} enviando={acao.isPending} aoAnexar={agir} />
      </Folha>
      <Folha aberta={!!pedeMotivo} titulo={pedeMotivo ? MOTIVOS[pedeMotivo].titulo : ''} aoFechar={() => setFolha('')}>
        {pedeMotivo ? (
          <>
            <Campo rotulo={MOTIVOS[pedeMotivo].rotulo} multiline value={motivo} onChangeText={setMotivo} />
            <Botao titulo={MOTIVOS[pedeMotivo].botao} variante={pedeMotivo === 'cancelar' ? 'perigo' : 'primario'} desativado={motivo.trim().length < MOTIVOS[pedeMotivo].minimo} carregando={acao.isPending} onPress={() => agir({ acao: pedeMotivo, motivo: motivo.trim() })} />
          </>
        ) : null}
      </Folha>
    </>
  );
}

function Exigidos({ titulo, itens }: { titulo: string; itens: { rotulo: string; ok: boolean }[] }) {
  return (
    <View className="gap-1.5">
      <Texto variante="legenda" tom="suave">
        {titulo}
      </Texto>
      {itens.map((d) => (
        <View key={d.rotulo} className="flex-row items-center gap-2">
          <Icone nome={d.ok ? 'checkmark-circle' : 'ellipse-outline'} tamanho={16} cor={d.ok ? estado.sucesso : estado.alerta} />
          <Texto variante="legenda" className="flex-1">
            {d.rotulo}
          </Texto>
        </View>
      ))}
      {itens.length ? null : (
        <Texto variante="legenda" tom="fraco">
          Nenhum.
        </Texto>
      )}
    </View>
  );
}

function Pagar({ r, enviando, aoPagar }: { r: Rescisao; enviando: boolean; aoPagar: (a: AcaoRescisao) => void }) {
  const [quando, setQuando] = useState(dataBR(r.hoje));
  const [valor, setValor] = useState(dinheiroNoCampo(r.dados.valor_liquido));
  const [arquivos, setArquivos] = useState<ArquivoLocal[]>([]);
  const pagoEm = isoDaData(quando);
  return (
    <>
      <CampoData rotulo="Pago em" valor={quando} aoMudar={setQuando} hoje={r.hoje} />
      <CampoDinheiro rotulo="Valor pago" valor={valor} aoMudar={setValor} />
      <Anexos rotulo="Comprovante de pagamento" arquivos={arquivos} aoMudar={setArquivos} maximo={1} extensoes={EXTENSOES} maxMb={MAX_MB} cor={ROSA_RESCISAO} />
      <Botao titulo="Registrar pagamento" icone="checkmark" desativado={!pagoEm || !arquivos.length} carregando={enviando} onPress={() => pagoEm && aoPagar({ acao: 'pagar', pago_em: pagoEm, valor_pago: valor, comprovante: arquivos[0] })} />
    </>
  );
}

function Anexar({ r, enviando, aoAnexar }: { r: Rescisao; enviando: boolean; aoAnexar: (a: AcaoRescisao) => void }) {
  const [tipo, setTipo] = useState('');
  const [arquivos, setArquivos] = useState<ArquivoLocal[]>([]);
  return (
    <>
      <SeletorOpcao rotulo="Tipo do documento" placeholder="Escolha" opcoes={r.tipos_documento} valor={tipo} aoEscolher={setTipo} />
      <Anexos rotulo="Arquivo" arquivos={arquivos} aoMudar={setArquivos} maximo={1} extensoes={EXTENSOES} maxMb={MAX_MB} cor={ROSA_RESCISAO} />
      <Botao titulo="Anexar" icone="attach-outline" desativado={!tipo || !arquivos.length} carregando={enviando} onPress={() => aoAnexar({ acao: 'anexar', tipo, arquivo: arquivos[0] })} />
    </>
  );
}
