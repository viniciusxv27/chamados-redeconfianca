/**
 * Mais de um e-mail por usuário (webmail 08/12/2026): os e-mails ligados, trocar entre eles, desconectar um
 * (a caixa passa para o outro) e "Adicionar outro e-mail". Cada conta guarda a senha, a assinatura e as regras.
 */
import { router } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Campo, Cartao, Icone, Pressionavel, Texto } from '@/components/ui';
import { estado as corEstado, marca } from '@/constants/theme';
import { useConectar, useDesconectar, useEstadoEmail, useTrocarConta } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { ContaLigada } from '@/services/modulos/email';

export default function ContasEmail() {
  const cores = useCores();
  const estado = useEstadoEmail();
  const trocar = useTrocarConta();
  const desconectar = useDesconectar();
  const conectar = useConectar();
  const [adicionar, setAdicionar] = useState(false);
  const [emailDigitado, setEmail] = useState('');
  const [senha, setSenha] = useState('');
  const contas = estado.data?.contas ?? [];
  const dominio = estado.data?.dominio ?? '';

  function usar(c: ContaLigada) {
    if (c.em_uso) {
      router.back();
      return;
    }
    trocar.mutate(c.id, { onSuccess: () => router.back(), onError: (e) => Alert.alert('Não deu para trocar', mensagemDoErro(e)) });
  }

  function sair(c: ContaLigada) {
    Alert.alert(`Desconectar ${c.email}?`, 'A senha desse e-mail é apagada do portal (no app e na web). Os outros e-mails ligados continuam.', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Desconectar', style: 'destructive', onPress: () => desconectar.mutate(c.id, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  function entrar() {
    conectar.mutate(
      { emailDigitado: emailDigitado.trim(), senha },
      {
        onSuccess: () => {
          setSenha('');
          setEmail('');
          setAdicionar(false);
          router.back();
        },
      },
    );
  }

  return (
    <TelaModulo titulo="Seus e-mails" subtitulo="Troque entre os e-mails ligados ao seu usuário" carregando={estado.isPending} erro={estado.error} aoAtualizar={() => void estado.refetch()} atualizando={estado.isRefetching}>
      <View style={{ gap: 10 }}>
        {contas.map((c) => (
          <Cartao key={c.id} style={{ padding: 14, gap: 8, borderWidth: c.em_uso ? 1.5 : 0, borderColor: marca[500] }}>
            <Pressionavel onPress={() => usar(c)} disabled={trocar.isPending} accessibilityLabel={c.em_uso ? `${c.email}, aberto` : `Abrir ${c.email}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
              <Icone nome={c.em_uso ? 'checkmark-circle' : 'mail-outline'} tamanho={22} cor={c.em_uso ? marca[500] : cores.texto3} />
              <View style={{ flex: 1 }}>
                <Texto variante="corpoForte" numberOfLines={1}>
                  {c.email}
                </Texto>
                <Texto variante="legenda" tom={c.senha_recusada ? 'perigo' : 'fraco'}>
                  {c.senha_recusada ? 'Senha recusada: entre de novo' : c.em_uso ? 'Aberto agora' : 'Toque para abrir'}
                </Texto>
              </View>
            </Pressionavel>
            <Pressionavel onPress={() => sair(c)} hitSlop={8} style={{ alignSelf: 'flex-start' }}>
              <Texto variante="legenda" style={{ color: corEstado.perigo }}>
                Desconectar
              </Texto>
            </Pressionavel>
          </Cartao>
        ))}
      </View>

      {adicionar ? (
        <Cartao style={{ padding: 16, gap: 12 }}>
          <Texto variante="titulo3">Adicionar outro e-mail</Texto>
          <Campo
            rotulo="E-mail institucional"
            icone="at"
            placeholder={dominio ? `nome@${dominio}` : 'nome@empresa.com.br'}
            value={emailDigitado}
            onChangeText={setEmail}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="email-address"
            textContentType="username"
          />
          <Campo rotulo="Senha do e-mail" icone="lock-closed-outline" senha value={senha} onChangeText={setSenha} textContentType="password" onSubmitEditing={entrar} returnKeyType="go" />
          {conectar.isError ? (
            <Texto variante="legenda" tom="perigo">
              {mensagemDoErro(conectar.error)}
            </Texto>
          ) : null}
          <Botao titulo="Conectar" icone="log-in-outline" carregando={conectar.isPending} desativado={!emailDigitado.trim() || !senha} onPress={entrar} />
          <Texto variante="legenda" tom="fraco">
            A caixa passa a abrir no e-mail novo. Várias senhas erradas fazem o servidor bloquear o e-mail do portal por alguns minutos.
          </Texto>
        </Cartao>
      ) : (
        <Botao titulo="Adicionar outro e-mail" icone="add" variante="secundario" onPress={() => setAdicionar(true)} />
      )}
    </TelaModulo>
  );
}
