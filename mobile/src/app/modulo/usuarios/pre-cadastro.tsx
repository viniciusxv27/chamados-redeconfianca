/**
 * Pré-cadastro — /users/manage/users/pre-register/: criar (nome, e-mail, setor, hierarquia, cargo,
 * telefone, admissão), copiar/compartilhar o link para o colaborador concluir, e analisar quem
 * preencheu (aprovar ou reprovar com o motivo e os documentos a reenviar).
 */
import * as Clipboard from 'expo-clipboard';
import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, Share, View } from 'react-native';

import { AvisoErro, AvisoOk, Folha } from '@/components/chamados/folha';
import { CampoEmpresa } from '@/components/modulos/usuarios/empresa';
import { TelaModulo } from '@/components/modulos/comum';
import { dataCurta, dataIso, mascaraData } from '@/components/modulos/usuarios/pecas';
import { Botao, BotaoIcone, Campo, Cartao, Chip, Segmentado, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAnalisarPreCadastro, useCriarPreCadastro, usePreCadastros } from '@/hooks/modulos/usuarios';
import { mensagemDoErro } from '@/services/api';
import { gestaoUsuarios, type PreCadastroItem, type PreCadastros } from '@/services/modulos/usuarios';

type Aba = 'para_analisar' | 'pendentes' | 'reprovados';

async function compartilharLink(id: number) {
  try {
    const l = await gestaoUsuarios.linkPreCadastro(id);
    if (!l.link) return;
    await Clipboard.setStringAsync(l.link);
    await Share.share({ message: `Olá${l.nome ? `, ${l.nome.split(' ')[0]}` : ''}! Conclua seu cadastro no portal da Rede Confiança: ${l.link}` });
  } catch (e) {
    Alert.alert('Não deu', mensagemDoErro(e));
  }
}

export default function PreCadastro() {
  const { data, isPending, error, refetch, isRefetching } = usePreCadastros();
  const [aba, setAba] = useState<Aba>('para_analisar');
  const [novo, setNovo] = useState(false);
  const [reprovando, setReprovando] = useState<PreCadastroItem | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const analisar = useAnalisarPreCadastro();
  const lista = data?.[aba] ?? [];

  function aprovar(p: PreCadastroItem) {
    Alert.alert('Aprovar pré-cadastro', `Aprovar ${p.nome}? A pessoa entra na esteira de acessos (Acess).`, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Aprovar', onPress: () => analisar.mutate({ id: p.id, aprovar: true }, { onSuccess: (r) => setAviso(r.mensagem ?? 'Aprovado.'), onError: (e) => Alert.alert('Não deu', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <TelaModulo
      titulo="Pré-cadastro"
      subtitulo="Usuários"
      carregando={isPending}
      erro={error}
      aoAtualizar={refetch}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="add" rotulo="Novo pré-cadastro" onPress={() => setNovo(true)} />}>
      {data ? (
        <>
          <AvisoOk mensagem={aviso} />
          <Segmentado
            opcoes={[
              { valor: 'para_analisar', rotulo: `Analisar (${data.para_analisar.length})` },
              { valor: 'pendentes', rotulo: `Pendentes (${data.pendentes.length})` },
              { valor: 'reprovados', rotulo: `Reprovados (${data.reprovados.length})` },
            ]}
            valor={aba}
            aoMudar={setAba}
          />
          <Texto variante="legenda" tom="fraco">
            {`${data.aprovados} aprovados no total.`}
          </Texto>
          {lista.map((p) => (
            <Cartao key={p.id} style={{ padding: 16, gap: 8 }}>
              <Texto variante="corpoForte">{p.nome}</Texto>
              <Texto variante="legenda" tom="fraco">
                {[p.email, p.setor, p.cargo].filter(Boolean).join(' · ')}
              </Texto>
              <Texto variante="legenda" tom="fraco">
                {`Criado em ${dataCurta(p.criado_em) ?? '—'}${p.concluido_em ? ` · preenchido em ${dataCurta(p.concluido_em)}` : ''}`}
              </Texto>
              {p.motivo_reprovacao ? (
                <Texto variante="legenda" tom="perigo">
                  {`Motivo: ${p.motivo_reprovacao}`}
                </Texto>
              ) : null}
              <View className="flex-row flex-wrap gap-2">
                {aba === 'pendentes' ? <Botao titulo="Enviar link" icone="share-outline" tamanho="sm" larguraTotal={false} onPress={() => void compartilharLink(p.id)} /> : null}
                {aba === 'para_analisar' && data.pode_revisar ? (
                  <>
                    <Botao titulo="Aprovar" icone="checkmark" tamanho="sm" larguraTotal={false} onPress={() => aprovar(p)} />
                    <Botao titulo="Reprovar" icone="close" variante="perigo" tamanho="sm" larguraTotal={false} onPress={() => setReprovando(p)} />
                  </>
                ) : null}
                <Botao titulo="Ver ficha" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => router.push({ pathname: '/modulo/usuarios/[id]', params: { id: String(p.id) } } as unknown as Href)} />
              </View>
            </Cartao>
          ))}
          {!lista.length ? <Texto tom="fraco">Nada aqui.</Texto> : null}
          <FolhaNovo key={`n${novo}`} aberta={novo} dados={data} aoFechar={() => setNovo(false)} aoCriar={(m) => (setAviso(m), setAba('pendentes'))} />
          <FolhaReprovar key={`r${reprovando?.id ?? 0}`} alvo={reprovando} dados={data} aoFechar={() => setReprovando(null)} aoFeito={setAviso} />
        </>
      ) : null}
    </TelaModulo>
  );
}

function FolhaNovo({ aberta, dados, aoFechar, aoCriar }: { aberta: boolean; dados: PreCadastros; aoFechar: () => void; aoCriar: (m: string) => void }) {
  const criar = useCriarPreCadastro();
  const [v, setV] = useState({ nome: '', email: '', setor: null as number | null, hierarquia: 'PADRAO', cargo: '', telefone: '', admissao: '', empresa: '' });
  const hierarquias = dados.opcoes.hierarquias.map((h, i) => ({ id: i + 1, nome: h.rotulo, valor: h.valor }));
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Novo pré-cadastro"
      subtitulo="O colaborador recebe um link para completar os dados e enviar os documentos."
      acao={{
        titulo: 'Criar e enviar o link',
        carregando: criar.isPending,
        desativado: !v.nome.trim() || !v.email.trim(),
        onPress: () => {
          const admissao = dataIso(v.admissao);
          if (admissao === null) return Alert.alert('Data inválida', 'Use DD/MM/AAAA.');
          criar.mutate(
            { nome: v.nome.trim(), email: v.email.trim(), setor: v.setor ?? '', hierarquia: v.hierarquia, cargo: v.cargo.trim(), telefone: v.telefone.trim(), admissao, empresa_contratacao: v.empresa.trim() },
            {
              onSuccess: (r) => {
                aoFechar();
                aoCriar(r.mensagem ?? 'Pré-cadastro criado.');
                void compartilharLink(r.id);
              },
            },
          );
        },
      }}>
      <Campo rotulo="Nome completo" value={v.nome} onChangeText={(nome) => setV((a) => ({ ...a, nome }))} />
      <Campo rotulo="E-mail" value={v.email} onChangeText={(email) => setV((a) => ({ ...a, email }))} keyboardType="email-address" autoCapitalize="none" />
      <Seletor rotulo="Setor (loja)" placeholder="Escolha o setor" itens={dados.opcoes.setores} valor={v.setor} aoEscolher={(setor) => setV((a) => ({ ...a, setor }))} />
      <Seletor rotulo="Hierarquia" placeholder="Padrão" itens={hierarquias} valor={hierarquias.find((h) => h.valor === v.hierarquia)?.id ?? null} aoEscolher={(i) => setV((a) => ({ ...a, hierarquia: hierarquias[i - 1]?.valor ?? 'PADRAO' }))} />
      <Campo rotulo="Cargo" value={v.cargo} onChangeText={(cargo) => setV((a) => ({ ...a, cargo }))} autoCapitalize="characters" />
      <Campo rotulo="Telefone" value={v.telefone} onChangeText={(telefone) => setV((a) => ({ ...a, telefone }))} keyboardType="phone-pad" />
      <Campo rotulo="Admissão (DD/MM/AAAA)" value={v.admissao} onChangeText={(t) => setV((a) => ({ ...a, admissao: mascaraData(t) }))} keyboardType="number-pad" />
      <CampoEmpresa valor={v.empresa} aoMudar={(empresa) => setV((a) => ({ ...a, empresa }))} sugestoes={dados.opcoes.empresas_contratacao ?? []} />
      <Texto variante="legenda" tom="fraco">
        Salário, CNPJ da filial e XML do GEFAC: pela página do portal.
      </Texto>
      <AvisoErro mensagem={criar.isError ? mensagemDoErro(criar.error) : null} />
    </Folha>
  );
}

function FolhaReprovar({ alvo, dados, aoFechar, aoFeito }: { alvo: PreCadastroItem | null; dados: PreCadastros; aoFechar: () => void; aoFeito: (m: string) => void }) {
  const analisar = useAnalisarPreCadastro();
  const [motivo, setMotivo] = useState('');
  const [docs, setDocs] = useState<number[]>([]);
  return (
    <Folha
      aberta={!!alvo}
      aoFechar={aoFechar}
      titulo="Reprovar pré-cadastro"
      subtitulo={alvo ? `${alvo.nome} verá o motivo ao entrar no portal.` : undefined}
      acao={{
        titulo: 'Reprovar',
        variante: 'perigo',
        carregando: analisar.isPending,
        desativado: !motivo.trim(),
        onPress: () => alvo && analisar.mutate({ id: alvo.id, aprovar: false, motivo: motivo.trim(), documentos: docs }, { onSuccess: (r) => (aoFechar(), aoFeito(r.mensagem ?? 'Reprovado.')) }),
      }}>
      <Campo rotulo="Motivo" placeholder="O que o colaborador precisa ajustar" value={motivo} onChangeText={setMotivo} multiline />
      {dados.documentos_extras.length ? (
        <View style={{ gap: 8 }}>
          <Texto variante="legenda" tom="suave">
            Documentos a reenviar
          </Texto>
          <View className="flex-row flex-wrap gap-2">
            {dados.documentos_extras.map((d) => (
              <Chip key={d.id} rotulo={d.nome} ativo={docs.includes(d.id)} onPress={() => setDocs((a) => (a.includes(d.id) ? a.filter((x) => x !== d.id) : [...a, d.id]))} />
            ))}
          </View>
        </View>
      ) : null}
      <AvisoErro mensagem={analisar.isError ? mensagemDoErro(analisar.error) : null} />
    </Folha>
  );
}
