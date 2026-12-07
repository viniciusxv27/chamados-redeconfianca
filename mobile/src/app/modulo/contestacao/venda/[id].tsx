import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { View } from 'react-native';

import { abrirArquivo, LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { Aviso, avisar, COR_SITUACAO_VENDA, COR_STATUS, confirmar, corDoNao, EscolherEvidencia, FolhaTexto, Secao } from '@/components/modulos/contestacao/pecas';
import { Botao, Campo, Cartao, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useDeAcordoNoNao, useDesfazerNao, useManterNao, useResponderNao, useResponderSim, useResumoContestacao, useVenda } from '@/hooks/modulos/contestacao';
import type { Arquivo, Venda } from '@/services/modulos/contestacao';
import { reais } from '@/utils/dinheiro';
import { dataHora, prazo } from '@/utils/formatar';

/**
 * Uma venda da base: os dados da planilha e a resposta dela. O gerente responde Sim (motivo +
 * evidência, que sobe na hora para o carrinho) ou Não (com justificativa); o CN dono da venda dá
 * o de acordo ou discorda do Não; na discordância o gerente mantém o Não ou troca por Sim.
 */
export default function VendaDetalhe() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const consulta = useVenda(Number(id));
  const v = consulta.data;
  return (
    <TelaModulo
      titulo={v ? v.cliente || 'Venda' : 'Venda'}
      subtitulo={v ? `${v.filial} · ${v.vendedor}` : 'Contestação'}
      carregando={consulta.isPending}
      erro={consulta.isError ? consulta.error : undefined}
      aoAtualizar={() => void consulta.refetch()}
      atualizando={consulta.isRefetching}
      esqueleto="detalhe">
      {v ? <Conteudo v={v} /> : null}
    </TelaModulo>
  );
}

function Conteudo({ v }: { v: Venda }) {
  const resumo = useResumoContestacao();
  const minimo = resumo.data?.min_justificativa ?? 5;
  return (
    <>
      <View className="flex-row flex-wrap gap-2">
        <Selo texto={v.situacao_rotulo} cor={COR_SITUACAO_VENDA[v.situacao] ?? estado.secundaria} />
        {v.contestacao ? <Selo texto={`#${v.contestacao.id} · ${v.contestacao.status_rotulo}`} cor={COR_STATUS[v.contestacao.status] ?? estado.info} ponto={false} /> : null}
      </View>

      <Cartao style={{ paddingHorizontal: 16, paddingVertical: 6 }}>
        <LinhaValor rotulo="Receita" valor={reais(v.receita)} destaque />
        {v.recebido != null ? <LinhaValor rotulo="Recebido" valor={reais(v.recebido)} /> : null}
        <LinhaValor rotulo="Pilar" valor={v.pilar || '—'} />
        <LinhaValor rotulo="Plano / produto" valor={v.plano || '—'} />
        <LinhaValor rotulo="Data da venda" valor={v.data_venda || '—'} />
        <LinhaValor rotulo="Nº da venda" valor={v.numero_venda || '—'} />
        <LinhaValor rotulo="Número de acesso" valor={v.numero_acesso || '—'} />
        <LinhaValor rotulo="CPF/CNPJ" valor={v.cpf_cnpj || '—'} />
        {v.imei ? <LinhaValor rotulo="IMEI" valor={v.imei} /> : null}
        <LinhaValor rotulo="Gerente (planilha)" valor={v.gerente || '—'} />
        {v.coordenacao ? <LinhaValor rotulo="Coordenação" valor={v.coordenacao} /> : null}
      </Cartao>
      {v.observacao ? <Aviso texto={v.observacao} cor={estado.info} icone="chatbox-ellipses-outline" /> : null}

      {v.contestacao ? (
        <Botao titulo={`Ver a contestação #${v.contestacao.id}`} icone="document-text-outline" variante="secundario" onPress={() => router.push(`/modulo/contestacao/contestacao/${v.contestacao?.id}` as Href)} />
      ) : null}

      {v.nao ? <BlocoNao v={v} minimo={minimo} /> : null}
      {v.sim_de_outro && !v.meu_rascunho ? (
        <Aviso texto={`${v.sim_de_outro.nome} já respondeu Sim (${dataHora(v.sim_de_outro.em)})${v.sim_de_outro.tem_evidencia ? ' com evidência' : ', falta a evidência'}.`} cor={estado.sucesso} icone="checkmark-circle-outline" />
      ) : null}

      {v.pode_responder ? <Responder v={v} minimo={minimo} /> : null}

      {v.historico?.length ? (
        <Secao titulo="CONTESTAÇÕES DESTA VENDA">
          {v.historico.map((h) => (
            <Cartao key={h.id} onPress={() => router.push(`/modulo/contestacao/contestacao/${h.id}` as Href)} style={{ padding: 12 }}>
              <Texto variante="legenda">
                #{h.id} · {h.status_rotulo} · {dataHora(h.criada_em)}
              </Texto>
            </Cartao>
          ))}
        </Secao>
      ) : null}
    </>
  );
}

function BlocoNao({ v, minimo }: { v: Venda; minimo: number }) {
  const n = v.nao!;
  const deAcordo = useDeAcordoNoNao();
  const manter = useManterNao();
  const desfazer = useDesfazerNao(v.id);
  const [folha, setFolha] = useState<'discordar' | 'manter' | null>(null);
  return (
    <Secao titulo="RESPOSTA: NÃO">
      <Cartao style={{ padding: 14, gap: 8 }}>
        <Selo texto={n.situacao_cn_rotulo} cor={corDoNao(n)} />
        <Texto variante="corpo">{n.justificativa}</Texto>
        <Texto variante="legenda" tom="suave">
          {n.respondido_por ? `Respondido por ${n.respondido_por}` : ''}
          {n.em ? ` · ${dataHora(n.em)}` : ''}
          {n.cn ? ` · CN: ${n.cn}` : ''}
        </Texto>
        {n.situacao_cn === 'aguardando' && n.prazo_cn ? (
          <Texto variante="legenda" style={{ color: estado.alerta }}>
            De acordo do CN: {prazo(n.prazo_cn)}
          </Texto>
        ) : null}
        {n.situacao_cn === 'de_acordo' && n.de_acordo_dado_por ? (
          <Texto variante="legenda" tom="suave">
            De acordo dado por {n.de_acordo_dado_por}, pelo CN
          </Texto>
        ) : null}
        {n.cn_motivo ? (
          <Texto variante="legenda" style={{ color: estado.perigo }}>
            O CN discorda: {n.cn_motivo}
          </Texto>
        ) : null}
        {n.gerente_resposta ? (
          <Texto variante="legenda" tom="suave">
            Resposta do gerente{n.mantido_por ? ` (${n.mantido_por})` : ''}: {n.gerente_resposta}
          </Texto>
        ) : null}
      </Cartao>
      {n.eu_dou_de_acordo ? (
        <View className="flex-row gap-2">
          <Botao
            titulo={n.pelo_cn ? 'De acordo pelo CN' : 'De acordo'}
            icone="checkmark-outline"
            larguraTotal={false}
            carregando={deAcordo.isPending}
            onPress={async () => {
              // SUPERADMIN dá o de acordo em nome do CN (03/12/2026): confirma antes, como a web.
              if (n.pelo_cn && !(await confirmar('De acordo pelo CN', 'Dar o de acordo neste Não em nome do CN? Fica no histórico com o seu nome.', 'De acordo'))) return;
              void avisar(deAcordo.mutateAsync({ id: v.id, acao: 'de_acordo' }));
            }}
          />
          {n.eu_discordo ?? !n.pelo_cn ? (
            <Botao titulo="Discordo" icone="close-outline" variante="secundario" larguraTotal={false} onPress={() => setFolha('discordar')} />
          ) : null}
        </View>
      ) : null}
      {n.posso_manter ? <Botao titulo="Manter o Não" icone="hand-left-outline" variante="secundario" onPress={() => setFolha('manter')} /> : null}
      {v.pode_responder ? (
        <Botao
          titulo="Desfazer o Não"
          icone="arrow-undo-outline"
          variante="fantasma"
          carregando={desfazer.isPending}
          onPress={async () => {
            if (await confirmar('Desfazer o Não', 'A venda volta para "Sem resposta".', 'Desfazer')) void avisar(desfazer.mutateAsync(), 'A venda voltou para "Sem resposta".');
          }}
        />
      ) : null}
      <FolhaTexto
        aberta={folha === 'discordar'}
        titulo="Discordar do Não"
        rotulo="Por que você discorda?"
        explicacao="A venda volta para o gerente decidir."
        minimo={minimo}
        botao="Enviar discordância"
        carregando={deAcordo.isPending}
        aoFechar={() => setFolha(null)}
        aoConfirmar={(motivo) => void avisar(deAcordo.mutateAsync({ id: v.id, acao: 'discorda', motivo })).then((ok) => ok && setFolha(null))}
      />
      <FolhaTexto
        aberta={folha === 'manter'}
        titulo="Manter o Não"
        rotulo="Responda ao CN por que o Não fica"
        explicacao="Para contestar, use o Sim abaixo: o Não sai e a venda vai para o carrinho."
        minimo={minimo}
        botao="Manter o Não"
        carregando={manter.isPending}
        aoFechar={() => setFolha(null)}
        aoConfirmar={(resposta) => void avisar(manter.mutateAsync({ id: v.id, resposta })).then((ok) => ok && setFolha(null))}
      />
    </Secao>
  );
}

function Responder({ v, minimo }: { v: Venda; minimo: number }) {
  const sim = useResponderSim(v.id);
  const nao = useResponderNao(v.id);
  const meu = v.meu_rascunho;
  const [motivo, setMotivo] = useState(meu?.motivo ?? '');
  const [evidencia, setEvidencia] = useState<Arquivo | null>(null);
  const [folhaNao, setFolhaNao] = useState(false);

  async function salvarSim() {
    if (v.nao && !(await confirmar('Trocar por Sim', 'Esta venda está respondida como Não. Trocar a resposta por Sim?', 'Trocar'))) return;
    try {
      const r = await sim.mutateAsync({ motivo: motivo.trim(), evidencia, substituirNao: !!v.nao });
      setEvidencia(null);
      await avisar(Promise.resolve({ mensagem: `No carrinho: ${r.situacao_rotulo}.` }));
    } catch (erro) {
      await avisar(Promise.reject(erro));
    }
  }

  return (
    <Secao titulo={v.nao ? 'TROCAR A RESPOSTA' : meu ? 'SUA RESPOSTA: SIM' : 'RESPONDER'}>
      <Cartao style={{ padding: 16, gap: 12 }}>
        <Texto variante="corpoForte">Sim — contestar esta venda</Texto>
        <Campo rotulo="Motivo" value={motivo} onChangeText={setMotivo} multiline placeholder="Por que a venda deve ser paga?" />
        {meu?.tem_evidencia ? (
          <View className="flex-row items-center gap-2">
            <Texto variante="legenda" tom="suave" className="flex-1" numberOfLines={1}>
              Evidência no carrinho: {meu.evidencia_nome}
            </Texto>
            {meu.evidencia ? <Botao titulo="Ver" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={() => void abrirArquivo(meu.evidencia!, meu.evidencia_nome)} /> : null}
          </View>
        ) : null}
        <EscolherEvidencia rotulo={meu?.tem_evidencia ? 'Trocar a evidência' : 'Evidência (foto ou PDF)'} arquivo={evidencia} aoMudar={setEvidencia} />
        <Botao
          titulo={meu ? 'Salvar no carrinho' : 'Sim: pôr no carrinho'}
          icone="cart-outline"
          carregando={sim.isPending}
          desativado={!motivo.trim() && !evidencia}
          onPress={() => void salvarSim()}
        />
      </Cartao>
      {!v.nao ? (
        <Botao titulo="Não — não contestar" icone="close-circle-outline" variante="secundario" onPress={() => setFolhaNao(true)} />
      ) : null}
      <FolhaTexto
        aberta={folhaNao}
        titulo="Não contestar esta venda"
        rotulo="Justificativa"
        explicacao="O Não vale para a loja toda e tira a venda do carrinho de quem a tinha. O CN dono da venda dá o de acordo."
        minimo={minimo}
        botao="Responder Não"
        carregando={nao.isPending}
        aoFechar={() => setFolhaNao(false)}
        aoConfirmar={(justificativa) => void avisar(nao.mutateAsync(justificativa), 'Venda respondida como Não.').then((ok) => ok && setFolhaNao(false))}
      />
    </Secao>
  );
}
