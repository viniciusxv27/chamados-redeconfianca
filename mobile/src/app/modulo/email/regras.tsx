/**
 * Regras do e-mail (webmail 05/12/2026): "e-mails deste endereço ou domínio (e assunto, se quiser) vão sempre
 * para a pasta X" — criar, pausar, apagar e aplicar já ao que está na caixa de entrada. As regras rodam sozinhas
 * quando chega mensagem nova. Abre com ?remetente= (da mensagem) ou ?pasta= (da pasta) já preenchidos.
 */
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, Switch, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { caminhoBonito, EscolherPasta, ICONE_PAPEL } from '@/components/modulos/email/pecas';
import { Botao, Campo, Cartao, EstadoVazio, Icone, Pressionavel, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useOrganizar, usePastas, useRegras, useVigiarReconexao } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { email, type Pasta, type Regra } from '@/services/modulos/email';

export default function RegrasEmail() {
  const params = useLocalSearchParams<{ remetente?: string; pasta?: string }>();
  const cores = useCores();
  const regras = useRegras();
  const pastas = usePastas(true);
  useVigiarReconexao(regras.error ?? pastas.error);
  const lista = regras.data ?? [];
  const destinos = (pastas.data ?? []).filter((p) => p.papel !== 'entrada' && p.id.toUpperCase() !== 'INBOX');

  const [remetente, setRemetente] = useState(params.remetente ?? '');
  const [assunto, setAssunto] = useState('');
  const [pastaId, setPastaId] = useState(params.pasta ?? '');
  const [aplicarJa, setAplicarJa] = useState(true);
  const [escolher, setEscolher] = useState(false);
  const destino = (pastas.data ?? []).find((p) => p.id === pastaId);

  const salvar = useOrganizar(email.salvarRegra);
  const apagar = useOrganizar(email.apagarRegra);
  const aplicar = useOrganizar((id?: number) => email.aplicarRegras(id));

  function criar() {
    salvar.mutate(
      { remetente: remetente.trim(), assunto: assunto.trim(), pasta: pastaId, aplicar: aplicarJa },
      {
        onSuccess: (r) => {
          setRemetente('');
          setAssunto('');
          Alert.alert('Regra salva', r.movidas ? `${r.movidas} ${r.movidas === 1 ? 'mensagem já foi movida' : 'mensagens já foram movidas'} da caixa de entrada.` : 'Os próximos e-mails já vão para a pasta.');
        },
        onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)),
      },
    );
  }

  function aplicarAgora(id?: number) {
    aplicar.mutate(id, {
      onSuccess: (r) => Alert.alert('Pronto', r.movidas ? `${r.movidas} ${r.movidas === 1 ? 'mensagem movida' : 'mensagens movidas'}.` : 'Nada na caixa de entrada batia com as regras.'),
      onError: (e) => Alert.alert('Não deu para aplicar', mensagemDoErro(e)),
    });
  }

  return (
    <TelaModulo
      titulo="Regras"
      subtitulo="E-mails que vão sempre para uma pasta"
      carregando={regras.isPending}
      erro={regras.error}
      aoAtualizar={() => void regras.refetch()}
      atualizando={regras.isRefetching}>
      <Cartao style={{ padding: 16, gap: 12 }}>
        <Texto variante="titulo3">Nova regra</Texto>
        <Campo
          rotulo="Remetente (e-mail ou domínio)"
          icone="at"
          placeholder="joao@fornecedor.com ou fornecedor.com"
          value={remetente}
          onChangeText={setRemetente}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="email-address"
          ajuda="Só o domínio vale para todos os endereços dele."
        />
        <Campo rotulo="Assunto contém (opcional)" icone="text-outline" value={assunto} onChangeText={setAssunto} maxLength={200} />
        <Pressionavel
          onPress={() => setEscolher(true)}
          accessibilityLabel="Escolher a pasta de destino"
          style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 14, borderRadius: 12, borderWidth: 1, borderColor: cores.borda, backgroundColor: cores.superficie2 }}>
          <Icone nome={destino ? (ICONE_PAPEL[destino.papel] ?? 'folder-outline') : 'folder-open-outline'} tamanho={18} cor={marca[500]} />
          <Texto variante="corpo" className="flex-1" numberOfLines={1} style={{ color: destino ? cores.texto : cores.texto3 }}>
            {destino ? caminhoBonito(destino) : 'Pasta de destino'}
          </Texto>
          <Icone nome="chevron-down" tamanho={16} cor={cores.texto3} />
        </Pressionavel>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
          <Texto variante="legenda" className="flex-1">
            Mover já o que está na caixa de entrada
          </Texto>
          <Switch value={aplicarJa} onValueChange={setAplicarJa} trackColor={{ true: marca[500] }} />
        </View>
        <Botao titulo="Salvar regra" icone="checkmark-outline" carregando={salvar.isPending} desativado={!remetente.trim() || !pastaId} onPress={criar} />
      </Cartao>

      {lista.length ? (
        <>
          <Botao titulo="Aplicar todas agora" icone="flash-outline" variante="secundario" carregando={aplicar.isPending} onPress={() => aplicarAgora()} />
          <View style={{ gap: 10 }}>
            {lista.map((r) => (
              <LinhaRegra
                key={r.id}
                r={r}
                aoLigar={(ativa) => salvar.mutate({ id: r.id, ativa }, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) })}
                aoAplicar={() => aplicarAgora(r.id)}
                aoApagar={() =>
                  Alert.alert('Apagar a regra?', `${r.remetente} → ${r.pasta_nome}. Os e-mails já movidos ficam onde estão.`, [
                    { text: 'Cancelar', style: 'cancel' },
                    { text: 'Apagar', style: 'destructive', onPress: () => apagar.mutate(r.id, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
                  ])
                }
              />
            ))}
          </View>
        </>
      ) : (
        <EstadoVazio icone="funnel-outline" titulo="Nenhuma regra" texto="Crie uma regra para os e-mails de um endereço ou domínio irem sempre para uma pasta." />
      )}

      <EscolherPasta
        visivel={escolher}
        titulo="Vai para a pasta"
        pastas={destinos}
        atual={pastaId}
        aoFechar={() => setEscolher(false)}
        aoEscolher={(p: Pasta) => {
          setEscolher(false);
          setPastaId(p.id);
        }}
      />
    </TelaModulo>
  );
}

function LinhaRegra({ r, aoLigar, aoAplicar, aoApagar }: { r: Regra; aoLigar: (ativa: boolean) => void; aoAplicar: () => void; aoApagar: () => void }) {
  return (
    <Cartao style={{ padding: 14, gap: 8, opacity: r.ativa ? 1 : 0.6 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
        <View style={{ flex: 1, gap: 2 }}>
          <Texto variante="corpoForte" numberOfLines={1}>
            {r.dominio ? `Todo o domínio ${r.remetente}` : r.remetente}
          </Texto>
          {r.assunto ? (
            <Texto variante="legenda" tom="suave" numberOfLines={1}>
              {`Assunto com "${r.assunto}"`}
            </Texto>
          ) : null}
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
            <Icone nome="arrow-forward" tamanho={13} cor={marca[500]} />
            <Texto variante="legenda" tom="marca" numberOfLines={1}>
              {r.pasta_nome}
            </Texto>
          </View>
        </View>
        <Switch value={r.ativa} onValueChange={aoLigar} trackColor={{ true: marca[500] }} accessibilityLabel={r.ativa ? 'Pausar a regra' : 'Ligar a regra'} />
      </View>
      <Texto variante="legenda" tom="fraco">
        {`${r.movidas} ${r.movidas === 1 ? 'mensagem movida' : 'mensagens movidas'}${r.ativa ? '' : ' · pausada'}`}
      </Texto>
      <View style={{ flexDirection: 'row', gap: 16 }}>
        {r.ativa ? (
          <Pressionavel onPress={aoAplicar} hitSlop={8}>
            <Texto variante="legenda" tom="marca">
              Aplicar agora
            </Texto>
          </Pressionavel>
        ) : null}
        <Pressionavel onPress={aoApagar} hitSlop={8}>
          <Texto variante="legenda" style={{ color: estado.perigo }}>
            Apagar
          </Texto>
        </Pressionavel>
      </View>
    </Cartao>
  );
}
