import { useMemo, useState } from 'react';
import { Alert, Modal, ScrollView, View } from 'react-native';

import { Alternar, AvisoErro, Folha } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { Secao } from '@/components/modulos/vendas/pecas';
import { BarraDetalhe, Botao, Campo, Cartao, Chip, EstadoVazio, Selo, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAcessosVendas, useSalvarAcessoVendas } from '@/hooks/modulos/vendas_gestao';
import { mensagemDoErro } from '@/services/api';
import type { AcessosVendas, FuncaoVendas, PessoaVendas, SalvarAcessoVendas } from '@/services/modulos/vendas_gestao';
import { dataHora } from '@/utils/formatar';

const GRUPOS = [
  { valor: 'com', rotulo: 'Com acesso' },
  { valor: 'sem', rotulo: 'Sem acesso' },
  { valor: 'super', rotulo: 'SUPERADMIN' },
  { valor: 'todos', rotulo: 'Todos' },
] as const;
const PASSO = 40;
const semAcento = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** Marcar leva junto o que a função exige; desmarcar tira também as que dependem dela. */
function alternar(funcoes: FuncaoVendas[], chaves: string[], f: FuncaoVendas) {
  if (!chaves.includes(f.chave)) return Array.from(new Set([...chaves, f.chave, ...f.exige]));
  const fora = new Set([f.chave]);
  for (let mudou = true; mudou; ) {
    mudou = false;
    for (const x of funcoes) if (!fora.has(x.chave) && x.exige.some((e) => fora.has(e))) mudou = !!fora.add(x.chave);
  }
  return chaves.filter((c) => !fora.has(c));
}

/** /vendas/acessos/: quem entra em Vendas, por função, e a liberação para todas as lojas de uma vez. Só o SUPERADMIN. */
export default function AcessosDeVendas() {
  const q = useAcessosVendas();
  const d = q.data;
  const [grupo, setGrupo] = useState<(typeof GRUPOS)[number]['valor']>('com');
  const [busca, setBusca] = useState('');
  const [mostra, setMostra] = useState(PASSO);
  const [pessoa, setPessoa] = useState<PessoaVendas | null>(null);
  const [lojas, setLojas] = useState(false);
  const rotulo = useMemo(() => Object.fromEntries((d?.funcoes ?? []).map((f) => [f.chave, f.rotulo])), [d]);
  const lista = useMemo(() => {
    const t = semAcento(busca.trim());
    return (d?.pessoas ?? []).filter((p) => (grupo === 'todos' || p.grupo === grupo) && (!t || semAcento(`${p.nome} ${p.loja ?? ''}`).includes(t)));
  }, [d, grupo, busca]);

  return (
    <TelaModulo titulo="Acessos de Vendas" subtitulo="Cada função é liberada pelo SUPERADMIN" carregando={q.isPending} erro={q.isError && !d ? q.error : undefined} aoAtualizar={() => void q.refetch()} atualizando={q.isRefetching}>
      {d ? (
        <>
          <Cartao style={{ padding: 16, gap: 10 }}>
            <View className="flex-row items-center gap-2">
              <Texto variante="titulo3" className="flex-1">
                Todas as lojas
              </Texto>
              <Selo texto={d.lojas.ativo ? 'Liberado' : 'Desligado'} cor={d.lojas.ativo ? estado.sucesso : '#6B7280'} />
            </View>
            <Texto variante="legenda" tom="suave">
              {d.lojas.ativo
                ? `Vale para ${d.lojas.pessoas} pessoas de ${d.lojas.lojas} lojas, inclusive quem entrar depois: ${d.lojas.permissoes.map((c) => rotulo[c] ?? c).join(', ')}.`
                : `Libera as funções escolhidas para todo mundo que é de loja (${d.lojas.pessoas} pessoas de ${d.lojas.lojas} lojas), inclusive quem entrar depois.`}
            </Texto>
            {d.lojas.em ? (
              <Texto variante="legenda" tom="fraco">
                {[d.lojas.por, dataHora(d.lojas.em)].filter(Boolean).join(' · ')}
              </Texto>
            ) : null}
            <Botao titulo={d.lojas.ativo ? 'Mudar a liberação' : 'Liberar para todas as lojas'} icone="storefront-outline" variante={d.lojas.ativo ? 'secundario' : 'primario'} onPress={() => setLojas(true)} />
          </Cartao>

          <Campo
            icone="search"
            placeholder="Nome ou loja"
            value={busca}
            onChangeText={(v) => {
              setBusca(v);
              setMostra(PASSO);
            }}
            autoCorrect={false}
          />
          <View className="flex-row flex-wrap gap-2">
            {GRUPOS.map((g) => (
              <Chip
                key={g.valor}
                rotulo={`${g.rotulo} · ${d.contagem[g.valor]}`}
                ativo={grupo === g.valor}
                onPress={() => {
                  setGrupo(g.valor);
                  setMostra(PASSO);
                }}
              />
            ))}
          </View>
          {lista.length ? null : <EstadoVazio icone="person-outline" titulo="Ninguém aqui" />}
          {lista.slice(0, mostra).map((p) => (
            <Cartao key={p.id} onPress={p.grupo === 'super' ? undefined : () => setPessoa(p)} acessibilidade={`Acesso de ${p.nome}`} style={{ padding: 14, gap: 6 }}>
              <View className="flex-row items-center gap-2">
                <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                  {p.nome}
                </Texto>
                <SeloPessoa p={p} />
              </View>
              <Texto variante="legenda" tom="fraco">
                {[p.loja ?? 'Sem loja', p.ativo_no_portal ? '' : 'inativo no portal', p.pela_loja ? 'pela liberação das lojas' : ''].filter(Boolean).join(' · ')}
              </Texto>
              {p.grupo !== 'super' && p.permissoes.length ? (
                <Texto variante="legenda" tom="suave" numberOfLines={3}>
                  {p.permissoes.map((c) => rotulo[c] ?? c).join(', ')}
                </Texto>
              ) : null}
            </Cartao>
          ))}
          {lista.length > mostra ? <Botao titulo={`Ver mais (faltam ${lista.length - mostra})`} variante="fantasma" onPress={() => setMostra(mostra + PASSO)} /> : null}

          {d.historico.length ? (
            <Secao titulo="Histórico" icone="time-outline">
              {d.historico.map((h, i) => (
                <View key={i} className="gap-0.5 py-2">
                  <Texto variante="legenda">{`${h.registro} · ${h.campo}`}</Texto>
                  <Texto variante="legenda" tom="suave">{`${h.antes || '—'} → ${h.depois || '—'}`}</Texto>
                  <Texto variante="legenda" tom="fraco">{`${h.por} · ${dataHora(h.quando)}`}</Texto>
                </View>
              ))}
            </Secao>
          ) : null}

          {pessoa ? <EditorPessoa p={pessoa} d={d} aoFechar={() => setPessoa(null)} /> : null}
          <FolhaLojas key={String(lojas)} aberta={lojas} d={d} aoFechar={() => setLojas(false)} />
        </>
      ) : null}
    </TelaModulo>
  );
}

function SeloPessoa({ p }: { p: PessoaVendas }) {
  if (p.grupo === 'super') return <Selo texto="SUPERADMIN" cor={marca[500]} />;
  if (p.acesso && !p.acesso.ativo) return <Selo texto="Bloqueado" cor={estado.alerta} />;
  return p.grupo === 'com' ? <Selo texto="Com acesso" cor={estado.sucesso} /> : <Selo texto="Sem acesso" cor="#6B7280" />;
}

function Funcoes({ funcoes, chaves, aoMudar }: { funcoes: FuncaoVendas[]; chaves: string[]; aoMudar: (c: string[]) => void }) {
  return (
    <>
      {funcoes.map((f) => (
        <Alternar key={f.chave} rotulo={f.rotulo} ajuda={f.descricao} valor={chaves.includes(f.chave)} aoMudar={() => aoMudar(alternar(funcoes, chaves, f))} />
      ))}
    </>
  );
}

function EditorPessoa({ p, d, aoFechar }: { p: PessoaVendas; d: AcessosVendas; aoFechar: () => void }) {
  const salvar = useSalvarAcessoVendas();
  const [chaves, setChaves] = useState<string[]>(p.permissoes);
  const [ativo, setAtivo] = useState(p.acesso?.ativo ?? true);
  const [obs, setObs] = useState(p.acesso?.observacao ?? '');
  const pelaLoja = d.lojas.ativo && p.pela_loja;
  const enviar = (c: SalvarAcessoVendas) =>
    salvar.mutate(c, {
      onSuccess: (r) => {
        Alert.alert('Pronto', r.mensagem);
        aoFechar();
      },
    });

  return (
    <Modal visible animationType="slide" onRequestClose={aoFechar}>
      <Tela>
        <BarraDetalhe titulo={p.nome} direita={<Botao titulo="Fechar" variante="fantasma" tamanho="sm" larguraTotal={false} onPress={aoFechar} />} />
        <ScrollView contentContainerStyle={{ padding: 20, gap: 14, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
          <Texto variante="legenda" tom="suave">
            {p.loja ?? 'Sem loja'}
            {pelaLoja ? ' · entra pela liberação das lojas; o que marcar aqui soma com ela.' : ''}
          </Texto>
          <Funcoes funcoes={d.funcoes} chaves={chaves} aoMudar={setChaves} />
          <Alternar rotulo="Acesso ativo" ajuda="Desligado, a pessoa não entra em Vendas." valor={ativo} aoMudar={setAtivo} />
          <Campo rotulo="Observação" value={obs} onChangeText={setObs} maxLength={200} />
          <AvisoErro mensagem={salvar.isError ? mensagemDoErro(salvar.error) : null} />
          <Botao titulo="Salvar acesso" icone="save-outline" carregando={salvar.isPending} desativado={!chaves.length} onPress={() => enviar({ user: p.id, permissoes: chaves, ativo, observacao: obs.trim() })} />
          {p.acesso || pelaLoja ? (
            <Botao
              titulo={p.acesso && !p.acesso.ativo && d.lojas.ativo ? 'Voltar a valer a liberação da loja' : pelaLoja ? 'Barrar só esta pessoa' : 'Tirar o acesso'}
              variante="perigo"
              desativado={salvar.isPending}
              onPress={() =>
                Alert.alert('Confirmar?', p.nome, [
                  { text: 'Voltar', style: 'cancel' },
                  { text: 'Confirmar', style: 'destructive', onPress: () => enviar({ user: p.id, remover: true }) },
                ])
              }
            />
          ) : null}
        </ScrollView>
      </Tela>
    </Modal>
  );
}

function FolhaLojas({ aberta, d, aoFechar }: { aberta: boolean; d: AcessosVendas; aoFechar: () => void }) {
  const salvar = useSalvarAcessoVendas();
  const [chaves, setChaves] = useState<string[]>(d.lojas.permissoes);
  const enviar = (c: SalvarAcessoVendas) =>
    salvar.mutate(c, {
      onSuccess: (r) => {
        Alert.alert('Pronto', r.mensagem);
        aoFechar();
      },
    });
  return (
    <Folha
      aberta={aberta}
      aoFechar={aoFechar}
      titulo="Liberar para todas as lojas"
      subtitulo={`${d.lojas.pessoas} pessoas de ${d.lojas.lojas} lojas, e quem entrar depois.`}
      acao={{
        titulo: 'Salvar liberação',
        carregando: salvar.isPending,
        desativado: !chaves.length,
        onPress: () =>
          Alert.alert('Liberar para todas as lojas?', `Vale para ${d.lojas.pessoas} pessoas já agora.`, [
            { text: 'Voltar', style: 'cancel' },
            { text: 'Liberar', onPress: () => enviar({ acao: 'lojas', permissoes: chaves }) },
          ]),
      }}>
      <Funcoes funcoes={d.funcoes} chaves={chaves} aoMudar={setChaves} />
      <AvisoErro mensagem={salvar.isError ? mensagemDoErro(salvar.error) : null} />
      {d.lojas.ativo ? (
        <Botao
          titulo="Tirar a liberação das lojas"
          variante="perigo"
          desativado={salvar.isPending}
          onPress={() =>
            Alert.alert('Tirar a liberação das lojas?', 'Fica só quem tem liberação própria.', [
              { text: 'Voltar', style: 'cancel' },
              { text: 'Tirar', style: 'destructive', onPress: () => enviar({ acao: 'lojas', remover: true }) },
            ])
          }
        />
      ) : null}
    </Folha>
  );
}
