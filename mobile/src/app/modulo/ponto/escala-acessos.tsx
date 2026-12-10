/**
 * Acessos da escala (/ponto/escala/acessos/ da web, só o SUPERADMIN, 09/12/2026): liberar cada parte da escala
 * (semana, grupos, pedidos ao DP, envio para a Sólides; ver/editar — editar inclui ver) por pessoa, em lojas
 * escolhidas ou na rede; os acessos automáticos (gerente, coordenador da carteira, gestor global, DP) e a carga
 * padrão de quem não está em grupo. Grava pela própria view da web.
 */
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Folha } from '@/components/modulos/ponto/folha';
import { Botao, BotaoIcone, Campo, Cartao, Chip, Segmentado, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useAcessosEscala, useSalvarAcessoEscala } from '@/hooks/modulos/ponto-escala';
import { mensagemDoErro } from '@/services/api';
import type { AcessosEscala, LiberacaoEscala } from '@/services/modulos/ponto-escala';

type Edicao = { user: number | null; permissoes: string[]; alcance: 'LOJAS' | 'REDE'; lojas: number[]; observacao: string };
const NOVA: Edicao = { user: null, permissoes: [], alcance: 'LOJAS', lojas: [], observacao: '' };

export default function AcessosDaEscala() {
  const { data, isPending, isError, error, refetch, isRefetching } = useAcessosEscala();
  const salvar = useSalvarAcessoEscala();
  const [edicao, setEdicao] = useState<Edicao | null>(null);
  const [horas, setHoras] = useState('');
  const [buscaLoja, setBuscaLoja] = useState('');

  const ok = (r: { mensagem: string }) => Alert.alert('Acessos da escala', r.mensagem);
  const falhou = (e: unknown) => Alert.alert('Não deu certo', mensagemDoErro(e));

  function editar(l: LiberacaoEscala) {
    setBuscaLoja('');
    setEdicao({ user: l.user.id, permissoes: l.permissoes, alcance: l.alcance, lojas: l.lojas.map((x) => x.id), observacao: l.observacao ?? '' });
  }

  function gravar() {
    if (!edicao?.user) return;
    salvar.mutate({ acao: 'salvar', user: edicao.user, permissoes: edicao.permissoes, alcance: edicao.alcance, lojas: edicao.lojas, observacao: edicao.observacao }, { onSuccess: (r) => (setEdicao(null), ok(r)), onError: falhou });
  }

  function remover(l: LiberacaoEscala) {
    Alert.alert('Tirar a liberação?', `${l.user.nome} perde o que foi liberado aqui (os acessos automáticos continuam).`, [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Tirar', style: 'destructive', onPress: () => salvar.mutate({ acao: 'remover', user: l.user.id }, { onSuccess: ok, onError: falhou }) },
    ]);
  }

  function gravarPadrao() {
    const n = Number(horas);
    if (!Number.isInteger(n) || n < 1 || n > 60) return Alert.alert('Carga padrão', 'A carga padrão vai de 1 a 60 horas.');
    salvar.mutate({ acao: 'padrao', horas_padrao: n }, { onSuccess: (r) => (setHoras(''), ok(r)), onError: falhou });
  }

  return (
    <TelaModulo titulo="Acessos da escala" subtitulo="Quem vê e quem edita cada parte" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <Cartao style={{ padding: 16, gap: 10 }}>
            <Texto variante="corpoForte">{`Carga padrão: ${data.horas_padrao}h por semana`}</Texto>
            <Texto variante="legenda" tom="fraco">
              Meta de quem não está em nenhum grupo de escala.
            </Texto>
            <View className="flex-row items-end gap-2">
              <View className="flex-1">
                <Campo rotulo="Nova carga (h)" keyboardType="number-pad" maxLength={2} value={horas} onChangeText={setHoras} />
              </View>
              <Botao titulo="Salvar" tamanho="sm" larguraTotal={false} desativado={!horas} carregando={salvar.isPending} onPress={gravarPadrao} />
            </View>
          </Cartao>

          <Botao titulo="Nova liberação" icone="person-add-outline" onPress={() => (setBuscaLoja(''), setEdicao(NOVA))} />
          <Texto variante="titulo3">Liberações</Texto>
          {data.liberacoes.length ? (
            data.liberacoes.map((l) => (
              <Cartao key={l.user.id} style={{ padding: 14, gap: 6 }} onPress={() => editar(l)} acessibilidade={`Editar a liberação de ${l.user.nome}`}>
                <View className="flex-row items-center gap-2">
                  <View className="flex-1">
                    <Texto variante="corpoForte" numberOfLines={1}>
                      {l.user.nome}
                    </Texto>
                    <Texto variante="legenda" tom="fraco" numberOfLines={2}>
                      {[l.user.setor, l.alcance === 'REDE' ? 'Toda a rede' : l.lojas.map((x) => x.nome).join(', ') || 'nenhuma loja', l.observacao].filter(Boolean).join(' · ')}
                    </Texto>
                  </View>
                  <BotaoIcone icone="trash-outline" rotulo={`Tirar ${l.user.nome}`} cor={estado.perigo} onPress={() => remover(l)} />
                </View>
                <View className="flex-row flex-wrap gap-2">
                  {l.rotulos.map((r) => (
                    <Selo key={r} texto={r} cor={r.endsWith('Editar') ? estado.sucesso : estado.info} ponto={false} />
                  ))}
                  {!l.ativo ? <Selo texto="Desativada" cor="#6B7280" /> : null}
                </View>
              </Cartao>
            ))
          ) : (
            <Texto variante="legenda" tom="fraco">
              Ninguém liberado por aqui.
            </Texto>
          )}

          <Automaticos dados={data} />
        </>
      ) : null}

      <Folha aberta={!!edicao} titulo="Liberação da escala" aoFechar={() => setEdicao(null)}>
        {edicao && data ? (
          <ScrollView style={{ maxHeight: 520 }} contentContainerStyle={{ gap: 12 }} keyboardShouldPersistTaps="handled">
            <Seletor rotulo="Pessoa" placeholder="Escolha a pessoa" itens={data.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))} valor={edicao.user} aoEscolher={(v) => setEdicao({ ...edicao, user: v })} />
            {data.areas.map((a) => (
              <View key={a.valor} className="gap-2">
                <Texto variante="legenda" tom="suave">
                  {a.rotulo}
                </Texto>
                <View className="flex-row gap-2">
                  {data.acoes.map((ac) => {
                    const chave = `${a.valor}.${ac.valor}`;
                    const ativo = edicao.permissoes.includes(chave) || (ac.valor === 'ver' && edicao.permissoes.includes(`${a.valor}.editar`));
                    return (
                      <Chip
                        key={chave}
                        rotulo={ac.rotulo}
                        ativo={ativo}
                        onPress={() => {
                          const sem = edicao.permissoes.filter((x) => !x.startsWith(`${a.valor}.`));
                          // Editar inclui ver (como na web); desmarcar volta um nível.
                          const nova = ativo ? (ac.valor === 'editar' ? [...sem, `${a.valor}.ver`] : sem) : [...sem, chave];
                          setEdicao({ ...edicao, permissoes: nova });
                        }}
                      />
                    );
                  })}
                </View>
              </View>
            ))}
            <Segmentado
              opcoes={[
                { valor: 'LOJAS', rotulo: 'Lojas escolhidas' },
                { valor: 'REDE', rotulo: 'Toda a rede' },
              ]}
              valor={edicao.alcance}
              aoMudar={(v) => setEdicao({ ...edicao, alcance: v as 'LOJAS' | 'REDE' })}
            />
            {edicao.alcance === 'LOJAS' ? (
              <>
                <Campo icone="search" placeholder="Buscar loja" value={buscaLoja} onChangeText={setBuscaLoja} autoCorrect={false} />
                <View className="flex-row flex-wrap gap-2">
                  {data.lojas
                    .filter((x) => !buscaLoja || x.nome.toLowerCase().includes(buscaLoja.toLowerCase()) || edicao.lojas.includes(x.id))
                    .slice(0, 60)
                    .map((x) => (
                      <Chip
                        key={x.id}
                        rotulo={x.nome}
                        ativo={edicao.lojas.includes(x.id)}
                        onPress={() => setEdicao({ ...edicao, lojas: edicao.lojas.includes(x.id) ? edicao.lojas.filter((y) => y !== x.id) : [...edicao.lojas, x.id] })}
                      />
                    ))}
                </View>
              </>
            ) : null}
            <Campo rotulo="Observação (opcional)" value={edicao.observacao} onChangeText={(v) => setEdicao({ ...edicao, observacao: v })} maxLength={200} />
            <Botao titulo="Salvar liberação" icone="save-outline" desativado={!edicao.user || !edicao.permissoes.length} carregando={salvar.isPending} onPress={gravar} />
          </ScrollView>
        ) : null}
      </Folha>
    </TelaModulo>
  );
}

function Automaticos({ dados }: { dados: AcessosEscala }) {
  const a = dados.automaticos;
  const blocos: { titulo: string; linhas: string[] }[] = [
    { titulo: 'SUPERADMIN (tudo)', linhas: a.superadmins },
    { titulo: `Departamento Pessoal${a.setor_dp ? ` (${a.setor_dp})` : ''}: grupos, pedidos e Sólides`, linhas: a.pessoas_dp },
    { titulo: 'Gestores globais: semana e grupos de todas as lojas', linhas: a.gestores_globais },
    { titulo: 'Gerentes (grupo GERENTES): a semana das lojas deles', linhas: a.gerentes.map((g) => `${g.nome} — ${g.lojas || 'sem loja'}`) },
    { titulo: 'Coordenadores das carteiras: a semana das lojas da carteira', linhas: a.coordenadores.map((c) => `${c.nome ?? '—'} (${c.carteira}) — ${c.lojas}`) },
  ];
  return (
    <View className="gap-3">
      <Texto variante="titulo3">Acessos automáticos</Texto>
      {blocos.map((b) => (
        <Cartao key={b.titulo} style={{ padding: 14, gap: 4 }}>
          <Texto variante="corpoForte">{b.titulo}</Texto>
          {b.linhas.length ? (
            b.linhas.map((l, i) => (
              <Texto key={`${l}-${i}`} variante="legenda" tom="suave">
                {l}
              </Texto>
            ))
          ) : (
            <Texto variante="legenda" tom="fraco">
              Ninguém.
            </Texto>
          )}
        </Cartao>
      ))}
    </View>
  );
}
