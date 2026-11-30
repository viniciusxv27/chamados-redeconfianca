import * as Haptics from 'expo-haptics';
import { router } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { ArquivosEscolhidos, Aviso, EscolhaDePessoas, OpcaoGrande } from '@/components/modulos/impulso/form';
import { BarraDetalhe, Botao, CabecalhoGrande, Campo, Tela, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useEnviarIdeia, usePessoasDaIdeia } from '@/hooks/modulos/impulso';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoLocal } from '@/services/modulos/impulso';

/**
 * Nova ideia (/impulso/inovar/nova/): melhoria contínua ou projeto (projeto pede o antes e o depois),
 * até 3 pessoas além de você e até 5 anexos. Quem confere tudo é o portal (ideia_create).
 */
export default function NovaIdeia() {
  const pessoas = usePessoasDaIdeia();
  const enviar = useEnviarIdeia();
  const [tipo, setTipo] = useState<'MELHORIA' | 'PROJETO'>('MELHORIA');
  const [descricao, setDescricao] = useState('');
  const [impacto, setImpacto] = useState('');
  const [motivo, setMotivo] = useState('');
  const [hoje, setHoje] = useState('');
  const [deveria, setDeveria] = useState('');
  const [participantes, setParticipantes] = useState<number[]>([]);
  const [anexos, setAnexos] = useState<ArquivoLocal[]>([]);
  const projeto = tipo === 'PROJETO';
  const pronto = !!descricao.trim() && !!impacto.trim() && !!motivo.trim() && (!projeto || (!!hoje.trim() && !!deveria.trim()));

  return (
    <Tela>
      <BarraDetalhe titulo="Nova ideia" />
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView contentContainerStyle={{ paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
          <CabecalhoGrande titulo="Nova ideia" subtitulo="Inovar" />
          <View className="gap-5 px-5">
            <View className="flex-row gap-2">
              <OpcaoGrande icone="sync-outline" titulo="Melhoria contínua" texto="Um ajuste no jeito de fazer." ativo={!projeto} onPress={() => setTipo('MELHORIA')} />
              <OpcaoGrande icone="rocket-outline" titulo="Projeto" texto="Algo maior: conta o antes e o depois." ativo={projeto} onPress={() => setTipo('PROJETO')} />
            </View>
            <Campo rotulo={projeto ? 'Resumo do projeto *' : 'Qual é a sua ideia? *'} multiline value={descricao} onChangeText={setDescricao} placeholder="Informe de forma concreta." />
            <Campo rotulo="Setor de impacto *" value={impacto} onChangeText={setImpacto} maxLength={150} placeholder="Ex.: Lojas, Financeiro, Atendimento" />
            <Campo rotulo="Qual o motivo? *" multiline value={motivo} onChangeText={setMotivo} />
            {projeto ? (
              <>
                <Campo rotulo="Como funciona hoje *" multiline value={hoje} onChangeText={setHoje} />
                <Campo rotulo="Como deveria ser *" multiline value={deveria} onChangeText={setDeveria} />
              </>
            ) : null}
            <EscolhaDePessoas
              rotulo="Também participaram"
              acao="Incluir colegas"
              pessoas={pessoas.data?.pessoas ?? []}
              carregando={pessoas.isPending}
              escolhidos={participantes}
              aoMudar={setParticipantes}
              maximo={pessoas.data?.max_participantes ?? 3}
              ajuda={`Até ${pessoas.data?.max_participantes ?? 3} pessoas além de você. A ideia conta pontos para elas também.`}
            />
            <ArquivosEscolhidos arquivos={anexos} aoMudar={setAnexos} maximo={pessoas.data?.max_anexos ?? 5} limiteMb={25} ajuda="PDF, Office, imagem, MP4 ou ZIP, até 25 MB cada." />
            {enviar.isError ? (
              <Aviso cor={estado.perigo} icone="alert-circle-outline">
                <Texto variante="legenda">{mensagemDoErro(enviar.error)}</Texto>
              </Aviso>
            ) : null}
            <Botao
              titulo={projeto ? 'Enviar projeto' : 'Enviar ideia'}
              icone="paper-plane"
              desativado={!pronto}
              carregando={enviar.isPending}
              onPress={() =>
                enviar.mutate(
                  {
                    tipo,
                    descricao: descricao.trim(),
                    setor_impacto: impacto.trim(),
                    motivo: motivo.trim(),
                    como_funciona_hoje: projeto ? hoje.trim() : '',
                    como_deveria_ser: projeto ? deveria.trim() : '',
                    participantes,
                    anexos,
                  },
                  {
                    onSuccess: (r) => {
                      if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
                      router.back();
                      setTimeout(() => Alert.alert('Obrigado!', r.mensagem), 350);
                    },
                  },
                )
              }
            />
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
