/** Uma divergência inteira: o resumo, marcar/reabrir com observação, quem marcou e todas as colunas do SAP. */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { LinhaValor, TelaModulo } from '@/components/modulos/comum';
import { COR_TIPO, copiar, dia, Secao, SituacaoLinha } from '@/components/modulos/sap/pecas';
import { Botao, Campo, Cartao, Pressionavel, Selo, Texto } from '@/components/ui';
import { useFichaSap, useMarcarLinha } from '@/hooks/modulos/sap';
import { mensagemDoErro } from '@/services/api';
import type { LinhaSap } from '@/services/modulos/sap';
import { reais } from '@/utils/dinheiro';

/** IMEI errado: o serial de cada lado (toque para copiar), o produto, o valor, a data e por que o par casou. */
function ParImei({ l }: { l: LinhaSap }) {
  const par = l.imei_errado;
  if (!par) return null;
  const lado = (rotulo: string, serial?: string, produto?: string, valor?: string, data?: string) => (
    <Pressionavel disabled={!serial} onPress={() => void copiar(serial!)} escala={0.99} style={{ gap: 2, paddingVertical: 6 }}>
      <Texto variante="rotulo" tom="fraco">
        {rotulo}
      </Texto>
      <Texto variante="corpoForte" selectable>
        {serial || '—'}
      </Texto>
      <Texto variante="legenda" tom="suave">
        {[produto, valor ? reais(Number(valor)) : null, data].filter(Boolean).join(' · ') || '—'}
      </Texto>
    </Pressionavel>
  );
  return (
    <Secao titulo="IMEI errado" texto="Toque num serial para copiar.">
      <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
        {lado('No Vivo GO', par.serial_vivogo, par.produto_vivogo, par.valor_vivogo, par.data_vivogo)}
        {lado('No SAP', par.serial_sap, par.produto_sap, par.valor_sap, par.data_sap)}
        <Texto variante="legenda" style={{ paddingVertical: 6 }}>{`Por que casou: ${par.motivo}.`}</Texto>
        {par.duvida ? (
          <Texto variante="legenda" tom="perigo" style={{ paddingBottom: 6 }}>
            {`Confira qual é: também pode ser ${par.duvida}.`}
          </Texto>
        ) : null}
      </Cartao>
    </Secao>
  );
}

function Tratativa({ l }: { l: LinhaSap }) {
  const marcar = useMarcarLinha();
  const [obs, setObs] = useState(l.observacao ?? '');
  const enviar = (resolvida: boolean) =>
    marcar.mutate({ id: l.id, resolvida, observacao: obs.trim() }, { onSuccess: (r) => Alert.alert('Pronto', r.mensagem), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  return (
    <Secao titulo="Tratativa">
      <Campo rotulo="Observação" placeholder="O que foi feito nesta linha" value={obs} onChangeText={setObs} multiline maxLength={2000} />
      <Botao titulo={l.resolvida ? 'Salvar observação' : 'Marcar como resolvida'} icone="checkmark-circle-outline" carregando={marcar.isPending} onPress={() => enviar(true)} />
      {l.resolvida ? <Botao titulo="Reabrir" icone="arrow-undo-outline" variante="secundario" desativado={marcar.isPending} onPress={() => enviar(false)} /> : null}
    </Secao>
  );
}

export default function LinhaDaAuditoria() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const q = useFichaSap(Number(id) || 0);
  const l = q.data?.linha;

  return (
    <TelaModulo
      titulo={l ? (l.venda ? `Venda #${l.venda}` : 'Sem venda no Vivo GO') : 'Divergência'}
      subtitulo="Auditoria SAP"
      esqueleto="detalhe"
      carregando={q.isPending}
      erro={q.isError && !l ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching}>
      {l && q.data ? (
        <>
          <Cartao style={{ padding: 16, gap: 10 }}>
            <Selo texto={l.tipo ?? '—'} cor={COR_TIPO(l.tipo)} ponto={false} />
            {l.tambem ? (
              <Texto variante="legenda" tom="fraco">
                {`também: ${l.tambem.toLowerCase()}`}
              </Texto>
            ) : null}
            <SituacaoLinha l={l} />
            {l.diferente && !l.imei_errado ? <Texto>{l.diferente}</Texto> : null}
            <View>
              <LinhaValor rotulo="Data · loja" valor={`${dia(l.data_venda)} · ${l.loja ?? '—'}`} />
              <LinhaValor rotulo="Cliente" valor={l.cliente ?? '—'} />
              <LinhaValor rotulo="Nota" valor={[l.nota, l.status_nf].filter(Boolean).join(' · ') || '—'} />
              <LinhaValor rotulo="Pagamento" valor={l.forma_pagamento ?? '—'} />
              <LinhaValor rotulo="Valor no SAP" valor={reais(l.valor_sap)} />
              <LinhaValor rotulo="Valor no Vivo GO" valor={reais(l.valor_vivogo)} />
              <LinhaValor rotulo="Diferença" valor={reais(l.diferenca)} destaque />
            </View>
          </Cartao>

          <ParImei l={l} />
          {!l.imei_errado && l.conferir_imei ? (
            <Cartao style={{ padding: 14 }}>
              <Texto variante="legenda">{`Pode ser IMEI errado: ${l.conferir_imei}. Confira antes de tratar.`}</Texto>
            </Cartao>
          ) : null}

          <Tratativa key={`${l.id}-${l.quando}`} l={l} />

          <Secao titulo="Quem marcou">
            {q.data.historico.length ? (
              q.data.historico.map((h, i) => (
                <Texto key={i} variante="legenda" tom="suave">
                  {`${h.quem} ${h.resolvida ? 'marcou como resolvida' : 'reabriu'} em ${h.quando}${h.observacao ? ` — ${h.observacao}` : ''}`}
                </Texto>
              ))
            ) : (
              <Texto variante="legenda" tom="fraco">
                Ninguém marcou esta linha ainda.
              </Texto>
            )}
          </Secao>

          <Secao titulo="Como veio do SAP" texto="Toque num valor para copiar.">
            <Cartao style={{ paddingHorizontal: 16, paddingVertical: 8 }}>
              {q.data.campos.map((c) => (
                <Pressionavel key={c.coluna} disabled={!c.valor} onPress={() => void copiar(c.valor!)} escala={0.99} style={{ paddingVertical: 8, gap: 2 }}>
                  <Texto variante="rotulo" tom="fraco">
                    {c.coluna}
                  </Texto>
                  <Texto variante="legenda">{c.valor || '—'}</Texto>
                </Pressionavel>
              ))}
            </Cartao>
          </Secao>
        </>
      ) : null}
    </TelaModulo>
  );
}
