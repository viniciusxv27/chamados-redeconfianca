/**
 * Perfil e conta — o que a web oferece à própria pessoa (/users/profile/, /users/settings/,
 * /notifications/settings/, /users/change-password/): dados editáveis, foto, senha, tema,
 * preferências de notificação e o popup de experiência. A chave pessoal do Claude, o extrato de C$
 * e a ajuda abrem a página do portal dentro do app.
 */
import * as Application from 'expo-application';
import * as Haptics from 'expo-haptics';
import { useState } from 'react';
import { ActivityIndicator, Alert, Platform, ScrollView, View } from 'react-native';
import Animated, { FadeInDown } from 'react-native-reanimated';

import { AvisoErro, AvisoOk, Alternar, escolherArquivos, Folha } from '@/components/chamados/folha';
import { Avatar, Campo, Cartao, CabecalhoGrande, Icone, type NomeIcone, Pressionavel, Segmentado, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useFotoPerfil, useNotificacoesPerfil, usePerfil, usePopupExperiencia, useSalvarPerfil, useTemaDoPortal, useTrocarSenha } from '@/hooks/consultas';
import { mensagemDoErro, URL_PORTAL } from '@/services/api';
import type { PerfilConta } from '@/services/tipos';
import { useSessao } from '@/providers/sessao';
import { type PreferenciaTema, useTema } from '@/providers/tema';
import { abrirNoPortal } from '@/utils/links';

type Folhas = null | 'dados' | 'senha' | 'notificacoes';

export default function Perfil() {
  const { usuario, sair } = useSessao();
  const { preferencia, escolher } = useTema();
  const perfil = usePerfil();
  const foto = useFotoPerfil();
  const temaPortal = useTemaDoPortal();
  const popup = usePopupExperiencia();
  const [folha, setFolha] = useState<Folhas>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const p = perfil.data;
  const pessoa = p?.usuario ?? usuario;

  function avisar(m: string) {
    setAviso(m);
    if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
    setTimeout(() => setAviso(null), 4000);
  }

  function confirmarSaida() {
    if (Platform.OS === 'web') {
      void sair();
      return;
    }
    Alert.alert('Sair do app?', 'Você vai precisar entrar de novo com e-mail e senha.', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Sair', style: 'destructive', onPress: () => void sair() },
    ]);
  }

  async function trocarFoto(origem: 'camera' | 'fotos') {
    const [arquivo] = await escolherArquivos(origem, { multiplos: false, limite: 1 });
    if (!arquivo) return;
    foto.mutate(arquivo, { onSuccess: () => avisar('Foto atualizada.'), onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) });
  }

  function escolherFoto() {
    if (Platform.OS === 'web') return void trocarFoto('fotos');
    Alert.alert('Foto do perfil', undefined, [
      { text: 'Tirar foto', onPress: () => void trocarFoto('camera') },
      { text: 'Escolher da galeria', onPress: () => void trocarFoto('fotos') },
      { text: 'Cancelar', style: 'cancel' },
    ]);
  }

  // O tema também vai para o cadastro (set_theme_view): a escolha acompanha a pessoa no computador.
  function mudarTema(t: PreferenciaTema) {
    escolher(t);
    if (t !== 'sistema') temaPortal.mutate(t === 'escuro' ? 'dark' : 'light');
  }

  return (
    <Tela topo>
      <CabecalhoGrande titulo="Perfil" />
      <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 26, paddingBottom: 48 }}>
        <AvisoOk mensagem={aviso} />
        <Animated.View entering={FadeInDown.duration(400)}>
          <Cartao style={{ padding: 20, alignItems: 'center', gap: 10 }}>
            <Pressionavel onPress={escolherFoto} accessibilityLabel="Trocar a foto do perfil" escala={0.95}>
              <View>
                <Avatar nome={pessoa?.nome ?? '?'} foto={pessoa?.foto} tamanho={84} borda={marca[500]} />
                <View style={{ position: 'absolute', right: -2, bottom: -2, width: 30, height: 30, borderRadius: 15, backgroundColor: marca[500], alignItems: 'center', justifyContent: 'center', borderWidth: 2, borderColor: '#fff' }}>
                  {foto.isPending ? <ActivityIndicator color="#fff" size="small" /> : <Icone nome="camera" tamanho={15} cor="#fff" />}
                </View>
              </View>
            </Pressionavel>
            <View className="items-center gap-1">
              <Texto variante="titulo2" className="text-center">
                {pessoa?.nome}
              </Texto>
              <Texto tom="suave" className="text-center">
                {[pessoa?.cargo, pessoa?.setor].filter(Boolean).join(' · ') || pessoa?.email}
              </Texto>
              {pessoa?.hierarquia_nome ? (
                <View className="mt-1 rounded-full px-3 py-1" style={{ backgroundColor: `${marca[500]}1F` }}>
                  <Texto variante="legenda" tom="marca">
                    {pessoa.hierarquia_nome}
                  </Texto>
                </View>
              ) : null}
            </View>
          </Cartao>
        </Animated.View>

        <Animated.View entering={FadeInDown.delay(60).duration(400)} className="gap-2">
          <View className="flex-row items-center justify-between px-1">
            <Texto variante="rotulo" tom="fraco">
              Meus dados
            </Texto>
            {p ? (
              <Pressionavel onPress={() => setFolha('dados')} hitSlop={8} accessibilityLabel="Editar meus dados">
                <Texto variante="legenda" tom="marca">
                  Editar
                </Texto>
              </Pressionavel>
            ) : null}
          </View>
          <Cartao style={{ overflow: 'hidden' }}>
            <Item icone="mail-outline" rotulo="E-mail" valor={p?.editaveis.email ?? pessoa?.email} />
            <Divisor />
            <Item icone="call-outline" rotulo="Telefone" valor={(p ? p.editaveis.telefone : pessoa?.telefone) || 'Não informado'} />
            <Divisor />
            <Item icone="shirt-outline" rotulo="Uniforme (blusa / calça)" valor={p ? [p.editaveis.blusa || '—', p.editaveis.calca || '—'].join(' / ') : '—'} />
            <Divisor />
            <Item icone="analytics-outline" rotulo="Perfil DISC" valor={p?.editaveis.disc || '—'} />
            <Divisor />
            <Item icone="business-outline" rotulo="Setores" valor={pessoa?.setores?.join(', ') || '—'} />
            {p?.cadastro.admissao ? (
              <>
                <Divisor />
                <Item icone="calendar-outline" rotulo="Admissão" valor={p.cadastro.admissao.split('-').reverse().join('/')} />
              </>
            ) : null}
          </Cartao>
          <Texto variante="legenda" tom="fraco" className="px-1">
            Nome, cargo e setor só o RH muda.
          </Texto>
        </Animated.View>

        <Animated.View entering={FadeInDown.delay(100).duration(400)} className="gap-2">
          <Texto variante="rotulo" tom="fraco" className="px-1">
            Aparência
          </Texto>
          <Segmentado<PreferenciaTema>
            opcoes={[
              { valor: 'sistema', rotulo: 'Sistema' },
              { valor: 'claro', rotulo: 'Claro' },
              { valor: 'escuro', rotulo: 'Escuro' },
            ]}
            valor={preferencia}
            aoMudar={mudarTema}
          />
        </Animated.View>

        <Animated.View entering={FadeInDown.delay(140).duration(400)} className="gap-2">
          <Texto variante="rotulo" tom="fraco" className="px-1">
            Conta
          </Texto>
          <Cartao style={{ overflow: 'hidden' }}>
            <Item icone="notifications-outline" rotulo="Notificações" onPress={p ? () => setFolha('notificacoes') : undefined} />
            {p?.popup_experiencia ? (
              <>
                <Divisor />
                <View className="px-4">
                  <Alternar
                    rotulo="Alertas de janela de experiência"
                    ajuda="Popup da home com quem está perto do fim da experiência."
                    valor={p.popup_experiencia.ligado}
                    desativado={popup.isPending}
                    aoMudar={(v) => popup.mutate(v)}
                  />
                </View>
              </>
            ) : null}
            <Divisor />
            <Item icone="key-outline" rotulo="Trocar senha" onPress={() => setFolha('senha')} />
          </Cartao>
        </Animated.View>

        <Animated.View entering={FadeInDown.delay(200).duration(400)} className="gap-2">
          <Texto variante="rotulo" tom="fraco" className="px-1">
            Portal
          </Texto>
          <Cartao style={{ overflow: 'hidden' }}>
            <Item icone="sparkles-outline" rotulo="Configurações (chave do Claude)" onPress={() => abrirNoPortal(p?.url_configuracoes ?? '/users/settings/', 'Configurações')} />
            <Divisor />
            <Item icone="wallet-outline" rotulo="Meu extrato de C$" onPress={() => abrirNoPortal(p?.url_extrato_cs ?? '/users/my-cs/', 'Extrato de C$')} />
            <Divisor />
            <Item icone="help-buoy-outline" rotulo="Ajuda e tutoriais" onPress={() => abrirNoPortal(p?.url_ajuda ?? '/users/help/', 'Ajuda')} />
            <Divisor />
            <Item icone="globe-outline" rotulo="Abrir o portal completo" onPress={() => abrirNoPortal('/', 'Portal')} />
            <Divisor />
            <Item icone="log-out-outline" rotulo="Sair" cor={estado.perigo} onPress={confirmarSaida} />
          </Cartao>
        </Animated.View>

        <Texto variante="legenda" tom="fraco" className="text-center">
          Rede Confiança · versão {Application.nativeApplicationVersion ?? '1.0.0'}
          {'\n'}
          {URL_PORTAL.replace(/^https?:\/\//, '')}
        </Texto>
      </ScrollView>

      {p ? (
        <>
          <FolhaDados key={`dados-${folha === 'dados'}`} perfil={p} aberta={folha === 'dados'} aoFechar={() => setFolha(null)} aoSalvar={avisar} />
          <FolhaNotificacoes key={`notif-${folha === 'notificacoes'}`} perfil={p} aberta={folha === 'notificacoes'} aoFechar={() => setFolha(null)} aoSalvar={avisar} />
        </>
      ) : null}
      <FolhaSenha key={`senha-${folha === 'senha'}`} aberta={folha === 'senha'} aoFechar={() => setFolha(null)} aoSalvar={avisar} />
    </Tela>
  );
}

function FolhaDados({ perfil, aberta, aoFechar, aoSalvar }: { perfil: PerfilConta; aberta: boolean; aoFechar: () => void; aoSalvar: (m: string) => void }) {
  const salvar = useSalvarPerfil();
  const [v, setV] = useState(perfil.editaveis);
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Meus dados"
      acao={{
        titulo: 'Salvar',
        carregando: salvar.isPending,
        desativado: !v.email.trim(),
        onPress: () =>
          salvar.mutate(
            { email: v.email.trim(), telefone: v.telefone.trim(), disc: v.disc.trim().toUpperCase(), blusa: v.blusa.trim().toUpperCase(), calca: v.calca.trim().toUpperCase() },
            {
              onSuccess: () => {
                aoFechar();
                aoSalvar('Perfil atualizado com sucesso!');
              },
            },
          ),
      }}>
      <Campo rotulo="E-mail" value={v.email} onChangeText={(email) => setV((a) => ({ ...a, email }))} keyboardType="email-address" autoCapitalize="none" ajuda="É também o login do portal e do app." />
      <Campo rotulo="Telefone" value={v.telefone} onChangeText={(telefone) => setV((a) => ({ ...a, telefone }))} keyboardType="phone-pad" />
      <Campo rotulo="Perfil DISC" value={v.disc} onChangeText={(disc) => setV((a) => ({ ...a, disc }))} maxLength={5} autoCapitalize="characters" placeholder="ex.: DISC" />
      <View className="flex-row gap-3">
        <View className="flex-1">
          <Campo rotulo="Blusa" value={v.blusa} onChangeText={(blusa) => setV((a) => ({ ...a, blusa }))} maxLength={3} autoCapitalize="characters" placeholder="P, M, G" />
        </View>
        <View className="flex-1">
          <Campo rotulo="Calça" value={v.calca} onChangeText={(calca) => setV((a) => ({ ...a, calca }))} maxLength={3} autoCapitalize="characters" placeholder="38, 40" />
        </View>
      </View>
      <AvisoErro mensagem={salvar.isError ? mensagemDoErro(salvar.error) : null} />
    </Folha>
  );
}

function FolhaSenha({ aberta, aoFechar, aoSalvar }: { aberta: boolean; aoFechar: () => void; aoSalvar: (m: string) => void }) {
  const trocar = useTrocarSenha();
  const [atual, setAtual] = useState('');
  const [nova, setNova] = useState('');
  const [confirmacao, setConfirmacao] = useState('');
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Trocar senha"
      subtitulo="A nova senha vale para o portal e para o app (pelo menos 8 caracteres)."
      acao={{
        titulo: 'Trocar senha',
        carregando: trocar.isPending,
        desativado: !atual || !nova || !confirmacao,
        onPress: () =>
          trocar.mutate(
            { atual, nova, confirmacao },
            {
              onSuccess: (r) => {
                aoFechar();
                aoSalvar(r.mensagem);
              },
            },
          ),
      }}>
      <Campo rotulo="Senha atual" value={atual} onChangeText={setAtual} senha autoCapitalize="none" />
      <Campo rotulo="Nova senha" value={nova} onChangeText={setNova} senha autoCapitalize="none" />
      <Campo rotulo="Confirme a nova senha" value={confirmacao} onChangeText={setConfirmacao} senha autoCapitalize="none" />
      <AvisoErro mensagem={trocar.isError ? mensagemDoErro(trocar.error) : null} />
    </Folha>
  );
}

function FolhaNotificacoes({ perfil, aberta, aoFechar, aoSalvar }: { perfil: PerfilConta; aberta: boolean; aoFechar: () => void; aoSalvar: (m: string) => void }) {
  const salvar = useNotificacoesPerfil();
  const n = perfil.notificacoes;
  const [ligados, setLigados] = useState<Record<string, boolean>>(() => Object.fromEntries([...n.canais, ...n.tipos].map((i) => [i.chave, i.ligado])));
  const [silencio, setSilencio] = useState(n.silencio);
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Notificações"
      subtitulo="Como e sobre o que o portal avisa você."
      acao={{
        titulo: 'Salvar preferências',
        carregando: salvar.isPending,
        onPress: () =>
          salvar.mutate(
            { ...ligados, quiet_hours_enabled: silencio.ligado, quiet_hours_start: silencio.inicio, quiet_hours_end: silencio.fim },
            {
              onSuccess: (r) => {
                aoFechar();
                aoSalvar(r.mensagem);
              },
            },
          ),
      }}>
      <Texto variante="rotulo" tom="fraco">
        Por onde
      </Texto>
      {n.canais.map((c) => (
        <Alternar key={c.chave} rotulo={c.rotulo} valor={!!ligados[c.chave]} aoMudar={(v) => setLigados((a) => ({ ...a, [c.chave]: v }))} />
      ))}
      <Texto variante="rotulo" tom="fraco">
        Sobre o quê
      </Texto>
      {n.tipos.map((c) => (
        <Alternar key={c.chave} rotulo={c.rotulo} valor={!!ligados[c.chave]} aoMudar={(v) => setLigados((a) => ({ ...a, [c.chave]: v }))} />
      ))}
      <Alternar rotulo="Horário silencioso" ajuda="Sem avisos nesse intervalo." valor={silencio.ligado} aoMudar={(ligado) => setSilencio((s) => ({ ...s, ligado }))} />
      {silencio.ligado ? (
        <View className="flex-row gap-3">
          <View className="flex-1">
            <Campo rotulo="Das (HH:MM)" value={silencio.inicio} onChangeText={(inicio) => setSilencio((s) => ({ ...s, inicio }))} placeholder="22:00" keyboardType="numbers-and-punctuation" maxLength={5} />
          </View>
          <View className="flex-1">
            <Campo rotulo="Até (HH:MM)" value={silencio.fim} onChangeText={(fim) => setSilencio((s) => ({ ...s, fim }))} placeholder="07:00" keyboardType="numbers-and-punctuation" maxLength={5} />
          </View>
        </View>
      ) : null}
      <AvisoErro mensagem={salvar.isError ? mensagemDoErro(salvar.error) : null} />
    </Folha>
  );
}

function Divisor() {
  const { cores } = useTema();
  return <View style={{ height: 1, backgroundColor: cores.bordaSuave, marginLeft: 52 }} />;
}

function Item({ icone, rotulo, valor, onPress, cor }: { icone: NomeIcone; rotulo: string; valor?: string | null; onPress?: () => void; cor?: string }) {
  const { cores } = useTema();
  const conteudo = (
    <View className="flex-row items-center gap-3 px-4 py-3.5">
      <Icone nome={icone} tamanho={20} cor={cor ?? cores.texto2} />
      <View className="flex-1">
        <Texto variante={valor ? 'legenda' : 'corpoForte'} tom={valor ? 'fraco' : 'padrao'} style={cor ? { color: cor } : undefined}>
          {rotulo}
        </Texto>
        {valor ? <Texto numberOfLines={2}>{valor}</Texto> : null}
      </View>
      {onPress ? <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} /> : null}
    </View>
  );
  return onPress ? (
    <Pressionavel onPress={onPress} escala={0.985} accessibilityLabel={rotulo}>
      {conteudo}
    </Pressionavel>
  ) : (
    conteudo
  );
}
