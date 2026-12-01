import { Image } from 'expo-image';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { type ReactNode, useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, RefreshControl, ScrollView, View } from 'react-native';

import { abrirArquivo, LinhaValor } from '@/components/modulos/comum';
import { Pilulas } from '@/components/modulos/mercadinho/formulario';
import { Aviso, COR_PADRAO, COR_SITUACAO, corDaResposta, dataBr, ROXO_RENOVA, SeloPadrao } from '@/components/modulos/renova/pecas';
import { BarraDetalhe, Botao, Campo, Cartao, EsqueletoDetalhe, EstadoErro, Icone, Pressionavel, Selo, Tela, Texto } from '@/components/ui';
import { estado, raios } from '@/constants/theme';
import { useAbrirChamadoRenova, useAprovacao, useExcluirRenova, useRecebimento, useRenova, useVendaRenova } from '@/hooks/modulos/renova';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type ItemResposta, renova as servico, type RenovaDetalhe } from '@/services/modulos/renova';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

function Secao({ titulo, children }: { titulo: string; children: ReactNode }) {
  return (
    <Cartao style={{ padding: 16, gap: 4 }}>
      <Texto variante="rotulo" tom="fraco" style={{ marginBottom: 4 }}>
        {titulo}
      </Texto>
      {children}
    </Cartao>
  );
}

function ListaItens({ itens }: { itens: ItemResposta[] }) {
  return (
    <View style={{ gap: 8 }}>
      {itens.map((i) => (
        <View key={i.chave} style={{ gap: 2 }}>
          <View className="flex-row items-center justify-between gap-3">
            <Texto variante="corpo" className="flex-1">
              {i.titulo}
            </Texto>
            <Selo texto={i.rotulo} cor={corDaResposta(i.valor)} />
          </View>
          {i.nota ? (
            <Texto variante="legenda" tom="suave">
              {i.nota}
            </Texto>
          ) : null}
        </View>
      ))}
    </View>
  );
}

/** Resposta da ação: o texto da web num alerta (aviso em amarelo vem junto). */
function avisar(r: { mensagem: string; aviso?: string | null }) {
  Alert.alert('Pronto', r.aviso && r.aviso !== r.mensagem ? `${r.mensagem}\n\n${r.aviso}` : r.mensagem);
}

function Acoes({ r }: { r: RenovaDetalhe }) {
  const [obs, setObs] = useState('');
  const [situacao, setSituacao] = useState<string>(r.recebimento);
  const [obsChegada, setObsChegada] = useState(r.recebimento_obs ?? '');
  const [venda, setVenda] = useState(r.numero_venda ?? '');
  const aprovacao = useAprovacao(r.id);
  const recebimento = useRecebimento(r.id);
  const chamado = useAbrirChamadoRenova(r.id);
  const salvarVenda = useVendaRenova(r.id);
  const erro = (e: unknown) => Alert.alert('Não deu certo', mensagemDoErro(e));

  const decidir = (decisao: 'aprovar' | 'reprovar') => {
    if (decisao === 'reprovar' && !obs.trim()) {
      Alert.alert('Diga o motivo', 'Diga ao vendedor por que a troca foi reprovada.');
      return;
    }
    Alert.alert(
      decisao === 'aprovar' ? 'Aprovar a troca?' : 'Reprovar a troca?',
      decisao === 'aprovar'
        ? `${r.codigo}: o chamado abre para o setor que recebe e o vendedor e o financeiro são avisados.`
        : `${r.codigo}: o cliente fica com o aparelho. O vendedor e o financeiro são avisados.`,
      [
        { text: 'Voltar', style: 'cancel' },
        { text: decisao === 'aprovar' ? 'Aprovar' : 'Reprovar', style: decisao === 'reprovar' ? 'destructive' : 'default', onPress: () => aprovacao.mutate({ decisao, observacao: obs.trim() }, { onSuccess: avisar, onError: erro }) },
      ],
    );
  };

  return (
    <>
      {r.acoes.decidir ? (
        <Cartao style={{ padding: 16, gap: 12, borderWidth: 1.5, borderColor: estado.alerta }}>
          <Texto variante="titulo3">Aprovação do gerente</Texto>
          <Texto variante="legenda" tom="suave">
            Confira as fotos, o checklist e o valor. Aprovada, o chamado abre para o setor que recebe o aparelho.
          </Texto>
          <Campo rotulo="Observação (obrigatória para reprovar)" value={obs} onChangeText={setObs} multiline maxLength={2000} />
          <View className="flex-row gap-3">
            <Botao titulo="Reprovar" variante="perigo" icone="close-circle-outline" onPress={() => decidir('reprovar')} carregando={aprovacao.isPending} style={{ flex: 1 }} />
            <Botao titulo="Aprovar" icone="checkmark-circle-outline" onPress={() => decidir('aprovar')} carregando={aprovacao.isPending} style={{ flex: 1 }} />
          </View>
        </Cartao>
      ) : null}

      {r.acoes.marcar_chegada ? (
        <Cartao style={{ padding: 16, gap: 12 }}>
          <Texto variante="titulo3">Chegada do aparelho</Texto>
          <Texto variante="legenda" tom="suave">
            {`Quem é do setor ${r.setor_recebedor ?? 'que recebe'} marca se o aparelho chegou. Fica registrado no chamado.`}
          </Texto>
          <Pilulas opcoes={r.recebimentos} valor={situacao} aoMudar={setSituacao} />
          <Campo rotulo="Observação (opcional)" value={obsChegada} onChangeText={setObsChegada} multiline maxLength={2000} />
          <Botao
            titulo="Salvar a chegada"
            icone="cube-outline"
            carregando={recebimento.isPending}
            onPress={() => recebimento.mutate({ situacao, observacao: obsChegada.trim() }, { onSuccess: avisar, onError: erro })}
          />
        </Cartao>
      ) : null}

      {r.acoes.reabrir_chamado ? (
        <Cartao style={{ padding: 16, gap: 10 }}>
          <Aviso texto="A troca foi aprovada, mas o chamado não abriu." cor={estado.alerta} icone="warning-outline" />
          <Botao titulo="Abrir o chamado agora" icone="ticket-outline" carregando={chamado.isPending} onPress={() => chamado.mutate(undefined, { onSuccess: avisar, onError: erro })} />
        </Cartao>
      ) : null}

      {r.acoes.editar_venda ? (
        <Cartao style={{ padding: 16, gap: 10 }}>
          <Texto variante="titulo3">Nº da venda (Vivo Go)</Texto>
          <Campo value={venda} onChangeText={setVenda} placeholder="Nº da venda do aparelho novo" maxLength={r.numero_venda_max} autoCapitalize="characters" autoCorrect={false} />
          <Botao
            titulo="Salvar o nº da venda"
            variante="secundario"
            icone="save-outline"
            carregando={salvarVenda.isPending}
            desativado={venda.trim() === (r.numero_venda ?? '')}
            onPress={() => salvarVenda.mutate(venda, { onSuccess: avisar, onError: erro })}
          />
        </Cartao>
      ) : null}
    </>
  );
}

function Exclusao({ r }: { r: RenovaDetalhe }) {
  const [aberta, setAberta] = useState(false);
  const [resumo, setResumo] = useState<string | null>(null);
  const [codigo, setCodigo] = useState('');
  const excluir = useExcluirRenova(r.id);
  const abrir = async () => {
    setAberta(true);
    try {
      const p = await servico.previaExclusao(r.id);
      setResumo(`${p.resumo}. Some junto: checklist, fotos (${p.fotos}), assinaturas${p.tem_contrato ? ', contrato' : ''}, aprovação e recebimento.`);
    } catch (e) {
      setResumo(mensagemDoErro(e));
    }
  };
  if (!aberta) return <Botao titulo="Excluir esta avaliação" variante="fantasma" icone="trash-outline" onPress={() => void abrir()} />;
  return (
    <Cartao style={{ padding: 16, gap: 10, borderWidth: 1.5, borderColor: estado.perigo }}>
      <Texto variante="titulo3">Excluir {r.codigo}</Texto>
      <Texto variante="legenda" tom="suave">
        {resumo ?? 'Carregando o que some junto…'}
      </Texto>
      <Aviso texto={`Não tem volta. ${r.chamado ? `O chamado #${r.chamado.id} continua, com a exclusão anotada no histórico.` : ''} Para confirmar, digite o código ${r.codigo}.`} />
      <Campo value={codigo} onChangeText={setCodigo} placeholder={r.codigo} autoCapitalize="characters" autoCorrect={false} />
      <View className="flex-row gap-3">
        <Botao titulo="Cancelar" variante="fantasma" onPress={() => setAberta(false)} style={{ flex: 1 }} />
        <Botao
          titulo="Excluir"
          variante="perigo"
          icone="trash-outline"
          carregando={excluir.isPending}
          desativado={codigo.replace(/\s+/g, '').toUpperCase() !== r.codigo}
          onPress={() =>
            excluir.mutate(codigo, {
              onSuccess: (s) => {
                Alert.alert('Excluída', s.mensagem);
                router.back();
              },
              onError: (e) => Alert.alert('Nada foi excluído', mensagemDoErro(e)),
            })
          }
          style={{ flex: 1 }}
        />
      </View>
    </Cartao>
  );
}

/** Avaliação do Renova (a /renova/<id>/ da web): checklist, fotos, valor, aprovação, chegada, venda e chamado. */
export default function DetalheRenova() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const renovaId = Number(id) || 0;
  const { data: r, isPending, error, refetch, isRefetching } = useRenova(renovaId);
  const cores = useCores();

  if (isPending || !r) {
    return (
      <Tela>
        <BarraDetalhe titulo="Vini Renova" />
        <View style={{ padding: 20 }}>{error ? <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} /> : <EsqueletoDetalhe />}</View>
      </Tela>
    );
  }

  const corSit = COR_SITUACAO[r.situacao.codigo] ?? ROXO_RENOVA;
  return (
    <Tela>
      <BarraDetalhe titulo={r.codigo} />
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView
          contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 8, paddingBottom: 80, gap: 16 }}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="on-drag"
          refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => void refetch()} tintColor={ROXO_RENOVA} colors={[ROXO_RENOVA]} />}>
          <View style={{ gap: 8 }}>
            <View className="flex-row flex-wrap gap-2">
              <Selo texto={r.situacao.rotulo} cor={corSit} />
              {r.chamado ? <Selo texto={`Chamado #${r.chamado.id}${r.chamado.status_nome ? ` · ${r.chamado.status_nome}` : ''}`} cor={cores.texto2} ponto={false} /> : null}
            </View>
            <Texto variante="titulo2">{r.aparelho}</Texto>
            <Texto variante="legenda" tom="suave">
              {`${r.loja ?? 'sem loja'} · avaliado em ${dataBr(r.data_avaliacao)} · ${r.vendedor}`}
            </Texto>
          </View>

          <Cartao style={{ padding: 16, gap: 10 }}>
            <View className="flex-row items-center gap-3">
              <SeloPadrao padrao={r.padrao} />
              <View className="flex-1">
                <Texto variante="corpoForte">{r.padrao ? `Padrão ${r.padrao} · ${r.padrao_nome ?? ''}` : 'Sem padrão'}</Texto>
                <Texto variante="legenda" tom="suave">
                  {r.saude_bateria != null ? `Bateria ${r.saude_bateria}%` : 'Bateria não informada'}
                </Texto>
              </View>
              <Texto variante="titulo3" style={{ color: ROXO_RENOVA }}>
                {reais(r.valor)}
              </Texto>
            </View>
            {r.padrao_motivos.length ? (
              <View style={{ gap: 4 }}>
                {r.padrao_motivos.map((m, i) => (
                  <Texto key={i} variante="legenda" style={{ color: COR_PADRAO[m.letra] ?? cores.texto2 }}>
                    {`${m.letra} · ${m.texto}`}
                  </Texto>
                ))}
              </View>
            ) : (
              <Texto variante="legenda" tom="suave">
                Nenhuma avaria sinalizada.
              </Texto>
            )}
          </Cartao>

          {r.aprovacao === 'PENDENTE' && r.gerentes.length ? (
            <Aviso texto={`Aguardando o gerente da loja: ${r.gerentes.join(', ')}.`} cor={estado.alerta} icone="information-circle-outline" />
          ) : null}
          {r.aprovacao === 'PENDENTE' && !r.gerentes.length ? (
            <Aviso texto="Não há gerente do grupo GERENTES nesta loja para aprovar. Avise o SUPERADMIN." cor={estado.alerta} icone="warning-outline" />
          ) : null}

          <Acoes r={r} />

          <View className="flex-row gap-3">
            {r.acoes.etiqueta ? <Botao titulo="Etiqueta" variante="secundario" icone="pricetag-outline" onPress={() => void abrirNoPortal(r.caminhos.etiqueta, `Etiqueta ${r.codigo}`)} style={{ flex: 1 }} /> : null}
            {r.acoes.contrato ? <Botao titulo="Contrato" variante="secundario" icone="document-text-outline" onPress={() => void abrirNoPortal(r.caminhos.contrato, `Contrato ${r.codigo}`)} style={{ flex: 1 }} /> : null}
          </View>
          {r.chamado ? <Botao titulo={`Abrir o chamado #${r.chamado.id}`} variante="fantasma" icone="ticket-outline" onPress={() => router.push(`/chamado/${r.chamado?.id}` as Href)} /> : null}

          {r.fotos.length ? (
            <Secao titulo={`Fotos (${r.fotos.length})`}>
              <View className="flex-row flex-wrap gap-2">
                {r.fotos.map((f) => (
                  <Pressionavel key={f.id} onPress={() => void abrirArquivo(f.url, `${r.codigo} ${f.titulo}`)} accessibilityRole="imagebutton" accessibilityLabel={f.titulo} style={{ width: '31%', gap: 4 }}>
                    <Image source={{ uri: f.url }} style={{ width: '100%', aspectRatio: 1, borderRadius: raios.md, backgroundColor: cores.superficie2 }} contentFit="cover" />
                    <Texto variante="legenda" tom="suave" numberOfLines={1}>
                      {f.titulo}
                    </Texto>
                  </Pressionavel>
                ))}
              </View>
            </Secao>
          ) : null}

          <Secao titulo="Aparelho">
            <LinhaValor rotulo="Modelo" valor={`${r.marca} ${r.modelo}`} />
            <LinhaValor rotulo="Armazenamento" valor={r.armazenamento} />
            {r.cor ? <LinhaValor rotulo="Cor" valor={r.cor} /> : null}
            <LinhaValor rotulo="IMEI 1" valor={r.imei1} />
            {r.imei2 ? <LinhaValor rotulo="IMEI 2" valor={r.imei2} /> : null}
            {r.tabela ? <LinhaValor rotulo="Valor no padrão A (tabela)" valor={reais(r.tabela.valor_a)} /> : null}
            <LinhaValor rotulo="Parecer" valor={r.parecer_nome} />
            <Pressionavel onPress={() => router.push(`/modulo/renova/consulta?url=${encodeURIComponent(r.consulta_imei_url)}` as Href)} accessibilityRole="link" style={{ flexDirection: 'row', alignItems: 'center', gap: 6, paddingTop: 6 }}>
              <Icone nome="shield-checkmark-outline" tamanho={16} cor={ROXO_RENOVA} />
              <Texto variante="legenda" style={{ color: ROXO_RENOVA }}>
                Consultar o IMEI (aparelho impedido)
              </Texto>
            </Pressionavel>
          </Secao>

          <Secao titulo="Troca e contrato">
            <LinhaValor rotulo="Nº da venda (Vivo Go)" valor={r.numero_venda ?? '—'} cor={r.numero_venda ? undefined : estado.perigo} />
            {r.aparelho_novo ? <LinhaValor rotulo="Aparelho novo" valor={r.aparelho_novo} /> : null}
            {r.cliente_nome ? <LinhaValor rotulo="Cliente" valor={r.cliente_nome} /> : null}
            {r.cliente_cpf ? <LinhaValor rotulo="CPF do cliente" valor={r.cliente_cpf} /> : null}
            {r.contrato_cidade ? <LinhaValor rotulo="Cidade do contrato" valor={r.contrato_cidade} /> : null}
            <LinhaValor rotulo="Contrato" valor={r.acoes.contrato ? 'Assinado pelo cliente' : 'Feito antes do contrato no portal'} />
          </Secao>

          <Secao titulo="Responsável e andamento">
            <LinhaValor rotulo="Vendedor" valor={r.vendedor} />
            {r.vendedor_cpf ? <LinhaValor rotulo="CPF do vendedor" valor={r.vendedor_cpf} /> : null}
            {r.criado_por ? <LinhaValor rotulo="Feito por" valor={`${r.criado_por}${r.criado_em ? ` · ${dataHora(r.criado_em)}` : ''}`} /> : null}
            <LinhaValor rotulo="Aprovação" valor={r.aprovacao_nome} />
            {r.aprovacao_por ? <LinhaValor rotulo="Decidido por" valor={`${r.aprovacao_por}${r.aprovacao_em ? ` · ${dataHora(r.aprovacao_em)}` : ''}`} /> : null}
            {r.aprovacao_obs ? (
              <Texto variante="legenda" tom="suave">
                {`Gerente: ${r.aprovacao_obs}`}
              </Texto>
            ) : null}
            <LinhaValor rotulo="Recebimento" valor={r.recebimento_nome} />
            {r.recebido_por ? <LinhaValor rotulo="Marcado por" valor={`${r.recebido_por}${r.recebido_em ? ` · ${dataHora(r.recebido_em)}` : ''}`} /> : null}
            {r.recebimento_obs ? (
              <Texto variante="legenda" tom="suave">
                {`Recebimento: ${r.recebimento_obs}`}
              </Texto>
            ) : null}
          </Secao>

          <Secao titulo="Itens obrigatórios">
            {r.itens_obrigatorios.map((i) => (
              <View key={i.chave} className="flex-row items-center gap-2" style={{ paddingVertical: 3 }}>
                <Icone nome={i.feito ? 'checkmark-circle' : 'close-circle'} tamanho={18} cor={i.feito ? estado.sucesso : estado.perigo} />
                <Texto variante="corpo" className="flex-1">
                  {i.titulo}
                </Texto>
              </View>
            ))}
          </Secao>
          <Secao titulo="Funcionalidades">
            <ListaItens itens={r.funcionalidades} />
          </Secao>
          <Secao titulo="Condição estética">
            <ListaItens itens={r.estetica} />
          </Secao>
          {r.observacoes ? (
            <Secao titulo="Observações gerais">
              <Texto variante="corpo">{r.observacoes}</Texto>
            </Secao>
          ) : null}

          {r.acoes.excluir ? <Exclusao r={r} /> : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
