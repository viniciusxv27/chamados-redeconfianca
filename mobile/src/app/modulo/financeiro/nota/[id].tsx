import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { abrirArquivo, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { avisarResultado, Aviso, CartaoTitulo, confirmar, Folha, FolhaTexto, Secao, SeloSituacao } from '@/components/modulos/financeiro/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useAcaoFinanceiro, useNota } from '@/hooks/modulos/financeiro';
import { financeiro, type Nota } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** A NF-e (financeiro/nota.html): dados, itens, DANFE/XML e as ações na SEFAZ — emitir só com confirmação clara. */
export default function DetalheNota() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const { data: n, isPending, error, refetch, isRefetching } = useNota(numero);
  const [folha, setFolha] = useState<'enviar' | 'cancelar' | 'corrigir' | null>(null);
  const consultar = useAcaoFinanceiro(() => financeiro.consultarNota(numero));
  const cancelar = useAcaoFinanceiro((j: string) => financeiro.cancelarNota(numero, j));
  const corrigir = useAcaoFinanceiro((c: string) => financeiro.corrigirNota(numero, c));
  const excluir = useAcaoFinanceiro(() => financeiro.excluirNota(numero));

  return (
    <TelaModulo
      titulo={n ? (n.numero ? `NF-e nº ${n.numero}` : `Rascunho #${n.id}`) : 'Nota fiscal'}
      subtitulo={n ? `${n.rotulo_tipo} · ${n.dest_nome}` : undefined}
      carregando={isPending}
      erro={error}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      esqueleto="detalhe"
      direita={n ? <BotaoIcone icone="open-outline" rotulo="Abrir no portal" onPress={() => void abrirNoPortal(n.caminho_web, 'Nota fiscal')} /> : undefined}>
      {n ? (
        <>
          <Cartao style={{ padding: 16, gap: 10 }}>
            <View className="flex-row items-center justify-between">
              <Texto variante="titulo2">{reais(n.valor_total)}</Texto>
              <SeloSituacao status={n.status} nome={n.status_nome} />
            </View>
            <View className="flex-row flex-wrap gap-2">
              {n.ambiente === '2' && n.origem === 'PORTAL' ? <Selo texto="homologação" cor={estado.alerta} ponto={false} /> : null}
              {n.origem !== 'PORTAL' ? <Selo texto={n.origem_nome} cor={estado.info} ponto={false} /> : null}
              {n.lancada ? <Selo texto="lançada no financeiro" cor={estado.sucesso} ponto={false} /> : null}
            </View>
            {n.cstat ? (
              <Texto variante="legenda" style={{ color: n.status === 'AUTORIZADA' ? estado.sucesso : n.status === 'REJEITADA' || n.status === 'DENEGADA' ? estado.perigo : undefined }}>
                {`${n.cstat} · ${n.motivo ?? ''}`}
              </Texto>
            ) : null}
            {n.chave ? (
              <View className="gap-0.5">
                <Texto variante="rotulo" tom="fraco">
                  Chave de acesso
                </Texto>
                <Texto variante="legenda" selectable>
                  {n.chave}
                </Texto>
              </View>
            ) : null}
          </Cartao>

          {n.problemas.length ? (
            <Aviso texto={`Antes de enviar, acerte: ${n.problemas.join(' · ')}`} cor={estado.perigo} icone="alert-circle-outline" />
          ) : null}

          <View className="gap-3">
            {n.pode.enviar ? (
              <Botao titulo={n.status === 'REJEITADA' ? 'Enviar de novo à SEFAZ' : 'Enviar para a SEFAZ'} icone="paper-plane-outline" desativado={!!n.pode.enviar_motivo} onPress={() => setFolha('enviar')} />
            ) : null}
            {n.pode.enviar && n.pode.enviar_motivo ? (
              <Texto variante="legenda" tom="fraco">
                {n.pode.enviar_motivo}
              </Texto>
            ) : null}
            {n.pode.lancar ? (
              <Botao
                titulo={n.titulos_tipo === 'PAGAR' ? 'Lançar em contas a pagar' : 'Lançar em contas a receber'}
                icone="cash-outline"
                variante={n.pode.enviar ? 'secundario' : 'primario'}
                onPress={() => router.push(`/modulo/financeiro/novo?nota=${n.id}` as Href)}
              />
            ) : null}
            <View className="flex-row flex-wrap gap-2">
              {n.danfe ? (
                <Botao titulo={n.danfe_previa ? 'Prévia da DANFE' : 'DANFE'} icone="document-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(n.danfe!, n.danfe_previa ? 'Prévia da DANFE' : 'DANFE')} />
              ) : null}
              {n.xml ? <Botao titulo="XML" icone="code-slash-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(n.xml!, 'XML da NF-e')} /> : null}
              {n.pode.consultar ? (
                <Botao
                  titulo="Consultar na SEFAZ"
                  icone="refresh"
                  variante="secundario"
                  tamanho="sm"
                  larguraTotal={false}
                  desativado={!n.config.ligado}
                  carregando={consultar.isPending}
                  onPress={() => void avisarResultado(consultar.mutateAsync(undefined))}
                />
              ) : null}
              {n.pode.editar ? (
                <Botao titulo="Editar rascunho (portal)" icone="create-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirNoPortal(`/financeiro/notas/${n.id}/editar/`, 'Editar NF-e')} />
              ) : null}
              {n.pode.copiar ? (
                <Botao titulo="Copiar (portal)" icone="copy-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void abrirNoPortal(`/financeiro/notas/nova/?copiar=${n.id}`, 'Nova NF-e')} />
              ) : null}
              {n.pode.devolver && n.chave ? (
                <Botao
                  titulo="Devolução (portal)"
                  icone="return-down-back-outline"
                  variante="secundario"
                  tamanho="sm"
                  larguraTotal={false}
                  onPress={() => void abrirNoPortal(`/financeiro/notas/nova/?tipo=devolucao&devolver=${n.chave}`, 'Devolução')}
                />
              ) : null}
              {n.pode.corrigir ? (
                <Botao titulo="Carta de correção" icone="document-text-outline" variante="secundario" tamanho="sm" larguraTotal={false} desativado={!n.config.ligado} onPress={() => setFolha('corrigir')} />
              ) : null}
              {n.pode.cancelar ? (
                <Botao titulo="Cancelar na SEFAZ" icone="ban-outline" variante="perigo" tamanho="sm" larguraTotal={false} desativado={!n.config.ligado} onPress={() => setFolha('cancelar')} />
              ) : null}
              {n.pode.excluir ? (
                <Botao
                  titulo={n.origem !== 'PORTAL' ? 'Tirar da lista' : 'Excluir rascunho'}
                  icone="trash-outline"
                  variante="perigo"
                  tamanho="sm"
                  larguraTotal={false}
                  carregando={excluir.isPending}
                  onPress={async () => {
                    const msg = n.origem !== 'PORTAL' ? 'Na SEFAZ nada muda; dá para importar o XML de novo.' : 'O rascunho some da lista.';
                    if (await confirmar(n.origem !== 'PORTAL' ? 'Tirar esta nota da lista?' : 'Excluir este rascunho?', msg, 'Excluir', true))
                      void avisarResultado(excluir.mutateAsync(undefined), () => router.back());
                  }}
                />
              ) : null}
            </View>
          </View>

          <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
            {n.emitente ? <LinhaValor rotulo={n.origem === 'TERCEIRO' ? 'Destinatário (nós)' : 'Emitente'} valor={`${n.emitente.nome} · ${n.emitente.cnpj}`} /> : null}
            <LinhaValor rotulo={n.origem === 'TERCEIRO' ? 'Emitente (fornecedor)' : n.tipo_operacao === '0' ? 'Remetente' : 'Destinatário'} valor={`${n.dest.nome} · ${n.dest.documento}`} />
            {n.dest.municipio ? <LinhaValor rotulo="Município" valor={n.dest.municipio} /> : null}
            <LinhaValor rotulo="Natureza" valor={n.natureza} />
            <LinhaValor rotulo="Finalidade" valor={n.finalidade_nome} />
            {n.protocolo ? <LinhaValor rotulo="Protocolo" valor={n.protocolo} /> : null}
            {n.emitida_em ? <LinhaValor rotulo="Emissão" valor={dataHora(n.emitida_em)} /> : null}
            {n.autorizada_em ? <LinhaValor rotulo="Autorizada em" valor={dataHora(n.autorizada_em)} /> : null}
            {n.cancelada_em ? <LinhaValor rotulo="Cancelada em" valor={dataHora(n.cancelada_em)} /> : null}
            {n.loja ? <LinhaValor rotulo="Loja" valor={n.loja.nome} /> : null}
          </Cartao>

          {n.itens.length ? (
            <Secao titulo={`Itens (${n.itens.length})`}>
              <Cartao style={{ padding: 14, gap: 10 }}>
                {n.itens.map((i) => (
                  <View key={i.ordem} className="flex-row justify-between gap-3">
                    <View className="flex-1">
                      <Texto variante="legenda">{i.descricao}</Texto>
                      <Texto variante="legenda" tom="fraco">{`${i.quantidade} ${i.unidade} × ${reais(i.valor_unitario)} · CFOP ${i.cfop} · NCM ${i.ncm}`}</Texto>
                    </View>
                    <Texto variante="legenda">{reais(i.valor_total)}</Texto>
                  </View>
                ))}
              </Cartao>
            </Secao>
          ) : null}

          <Secao titulo="Totais">
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
              <LinhaValor rotulo="Produtos" valor={reais(n.totais.produtos)} />
              {n.totais.desconto ? <LinhaValor rotulo="Desconto" valor={reais(n.totais.desconto)} /> : null}
              {n.totais.frete ? <LinhaValor rotulo="Frete" valor={reais(n.totais.frete)} /> : null}
              <LinhaValor rotulo="ICMS" valor={reais(n.totais.icms)} />
              <LinhaValor rotulo="PIS · Cofins" valor={`${reais(n.totais.pis)} · ${reais(n.totais.cofins)}`} />
              <LinhaValor rotulo="Total da nota" valor={reais(n.totais.total)} destaque />
            </Cartao>
          </Secao>

          {n.titulos.length ? (
            <Secao titulo={n.titulos_tipo === 'PAGAR' ? 'Contas a pagar' : 'Contas a receber'}>
              <View className="gap-3">
                {n.titulos.map((t) => (
                  <CartaoTitulo key={t.id} t={t} />
                ))}
              </View>
            </Secao>
          ) : null}

          {n.eventos.length ? (
            <Secao titulo="Eventos">
              <Cartao style={{ padding: 14, gap: 10 }}>
                {n.eventos.map((e) => (
                  <View key={e.id} className="gap-0.5">
                    <Texto variante="legenda">{`${e.tipo_nome}${e.tipo === '110110' ? ` nº ${e.sequencia}` : ''} · ${e.sucesso ? 'registrado' : 'recusado'}`}</Texto>
                    <Texto variante="legenda" tom="fraco">{`${e.texto} · ${e.cstat ?? ''} ${e.motivo ?? ''} · ${dataHora(e.em)}`}</Texto>
                  </View>
                ))}
              </Cartao>
            </Secao>
          ) : null}

          {n.historico.length ? (
            <Secao titulo="Conversa com a SEFAZ">
              <Cartao style={{ padding: 14, gap: 8 }}>
                {n.historico.map((h, i) => (
                  <Texto key={i} variante="legenda" tom="suave">{`${h.quando} · ${h.operacao} · ${h.cstat} ${h.motivo}`}</Texto>
                ))}
              </Cartao>
            </Secao>
          ) : null}

          <FolhaEnviar nota={n} aberta={folha === 'enviar'} aoFechar={() => setFolha(null)} />
          <FolhaTexto
            aberta={folha === 'cancelar'}
            titulo={`Cancelar a NF-e nº ${n.numero ?? ''} na SEFAZ`}
            rotulo="Justificativa"
            minimo={15}
            explicacao={`Não tem volta.${n.pode_cancelar_ate ? ` Prazo usual: até ${dataHora(n.pode_cancelar_ate)} (24 h da autorização); depois a SEFAZ pode recusar.` : ''}`}
            botao="Cancelar na SEFAZ"
            perigo
            carregando={cancelar.isPending}
            aoFechar={() => setFolha(null)}
            aoConfirmar={async (j) => {
              if (await confirmar('Cancelar a nota na SEFAZ?', 'O cancelamento não tem volta.', 'Cancelar a nota', true))
                void avisarResultado(cancelar.mutateAsync(j), () => setFolha(null));
            }}
          />
          <FolhaTexto
            aberta={folha === 'corrigir'}
            titulo="Carta de correção"
            rotulo="O que corrigir"
            minimo={15}
            explicacao="Não corrige valores, impostos, CNPJ/CPF nem a data. Cada carta nova substitui a anterior."
            botao="Registrar na SEFAZ"
            carregando={corrigir.isPending}
            aoFechar={() => setFolha(null)}
            aoConfirmar={(c) => void avisarResultado(corrigir.mutateAsync(c), () => setFolha(null))}
          />
        </>
      ) : null}
    </TelaModulo>
  );
}

/** Emitir é ato fiscal: resumo da nota e, em produção, digitar EMITIR para liberar o botão. */
function FolhaEnviar({ nota, aberta, aoFechar }: { nota: Nota; aberta: boolean; aoFechar: () => void }) {
  return (
    <Folha aberta={aberta} titulo={nota.config.producao ? 'Enviar para a SEFAZ de PRODUÇÃO' : 'Enviar para a SEFAZ (homologação)'} aoFechar={aoFechar}>
      {aberta ? <CorpoEnviar nota={nota} aoFechar={aoFechar} /> : null}
    </Folha>
  );
}

function CorpoEnviar({ nota, aoFechar }: { nota: Nota; aoFechar: () => void }) {
  const [digitado, setDigitado] = useState('');
  const enviar = useAcaoFinanceiro(() => financeiro.enviarNota(nota.id));
  const producao = nota.config.producao;
  const liberado = !producao || digitado.trim().toUpperCase() === 'EMITIR';
  return (
    <>
      <Aviso
        texto={producao ? 'A nota passa a valer como documento fiscal. Depois de autorizada, só cancelamento (24 h) ou carta de correção.' : 'Ambiente de teste: a nota não tem valor fiscal.'}
        cor={producao ? estado.perigo : estado.alerta}
        icone="alert-circle-outline"
      />
      <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
        <LinhaValor rotulo="Destinatário" valor={nota.dest.nome} />
        <LinhaValor rotulo="CNPJ/CPF" valor={nota.dest.documento} />
        <LinhaValor rotulo="Tipo" valor={`${nota.rotulo_tipo} · ${nota.natureza}`} />
        <LinhaValor rotulo="Itens" valor={String(nota.itens.length)} />
        <LinhaValor rotulo="Total" valor={reais(nota.totais.total)} destaque />
      </Cartao>
      {producao ? <Campo rotulo='Para confirmar, digite "EMITIR"' value={digitado} onChangeText={setDigitado} autoCapitalize="characters" autoCorrect={false} /> : null}
      <Botao
        titulo="Emitir agora"
        icone="paper-plane"
        desativado={!liberado}
        carregando={enviar.isPending}
        onPress={() => void avisarResultado(enviar.mutateAsync(undefined), aoFechar)}
      />
    </>
  );
}
