/**
 * Acessos de Fibras (o /fibras/acessos/ da web, só o SUPERADMIN): quem tem liberação, procurar qualquer pessoa,
 * marcar as funções (cada uma leva junto o que exige — o servidor completa), suspender, tirar o acesso e o
 * histórico de quem liberou o quê.
 */
import { useState } from 'react';
import { Alert, Modal, ScrollView, Switch, View } from 'react-native';

import { TelaModulo } from '@/components/modulos/comum';
import { Secao } from '@/components/modulos/fibras/pecas';
import { BarraDetalhe, Botao, Campo, Cartao, Chip, EstadoVazio, Selo, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useAcessosFibras, usePessoasFibras, useSalvarAcesso } from '@/hooks/modulos/fibras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { FuncaoFibras, PessoaAcesso } from '@/services/modulos/fibras';
import { dataHora } from '@/utils/formatar';

export default function AcessosFibras() {
  const q = useAcessosFibras();
  const d = q.data;
  const [busca, setBusca] = useState('');
  const pessoas = usePessoasFibras(busca);
  const [editando, setEditando] = useState<PessoaAcesso | null>(null);
  const rotulo = Object.fromEntries((d?.funcoes ?? []).map((f) => [f.chave, f.rotulo]));

  return (
    <TelaModulo
      titulo="Acessos"
      subtitulo="Quem entra em Fibras"
      carregando={q.isPending}
      erro={q.isError && !d ? q.error : undefined}
      aoAtualizar={() => void q.refetch()}
      atualizando={q.isRefetching}>
      {d ? (
        <>
          <Texto variante="legenda" tom="suave">
            {`${d.contagem.com} pessoa(s) com liberação · ${d.contagem.superadmin} SUPERADMIN (já têm tudo).`}
          </Texto>
          <Campo icone="search-outline" placeholder="Procurar pessoa para liberar (nome, e-mail, setor)" value={busca} onChangeText={setBusca} autoCapitalize="none" />
          {busca.trim().length >= 2 ? (
            <View className="gap-2">
              {(pessoas.data ?? []).map((p) => (
                <LinhaPessoa key={p.id} p={p} rotulo={rotulo} aoTocar={() => setEditando(p)} />
              ))}
              {pessoas.data && !pessoas.data.length ? <EstadoVazio icone="person-outline" titulo="Ninguém encontrado" /> : null}
            </View>
          ) : null}

          <Secao titulo="Com liberação" icone="key-outline" semCartao>
            {d.pessoas.length ? d.pessoas.map((p) => <LinhaPessoa key={p.id} p={p} rotulo={rotulo} aoTocar={() => setEditando(p)} />) : <EstadoVazio icone="key-outline" titulo="Ninguém liberado ainda" />}
          </Secao>

          {d.historico.length ? (
            <Secao titulo="Histórico" icone="time-outline">
              {d.historico.map((h) => (
                <View key={h.id} style={{ paddingVertical: 6, gap: 2 }}>
                  <Texto variante="corpoForte">{h.pessoa}</Texto>
                  <Texto variante="legenda" tom="suave">
                    {`${h.antes} → ${h.depois}`}
                  </Texto>
                  <Texto variante="legenda" tom="fraco">
                    {[h.por, dataHora(h.em)].filter(Boolean).join(' · ')}
                  </Texto>
                </View>
              ))}
            </Secao>
          ) : null}

          {editando ? <Editor pessoa={editando} funcoes={d.funcoes} aoFechar={() => setEditando(null)} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function LinhaPessoa({ p, rotulo, aoTocar }: { p: PessoaAcesso; rotulo: Record<string, string>; aoTocar: () => void }) {
  return (
    <Cartao onPress={p.superadmin ? undefined : aoTocar} acessibilidade={`Acesso de ${p.nome}`} style={{ padding: 12, gap: 4 }}>
      <View className="flex-row items-center gap-2">
        <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
          {p.nome}
        </Texto>
        {p.superadmin ? <Selo texto="SUPERADMIN" cor={marca[500]} /> : p.acesso ? <Selo texto={p.acesso.ativo ? 'Ativo' : 'Suspenso'} cor={p.acesso.ativo ? estado.sucesso : estado.alerta} /> : <Selo texto="Sem acesso" cor="#6B7280" />}
      </View>
      <Texto variante="legenda" tom="fraco" numberOfLines={1}>
        {[p.setor, p.email].filter(Boolean).join(' · ')}
      </Texto>
      {p.acesso ? (
        <Texto variante="legenda" tom="suave">
          {p.acesso.chaves.map((c) => rotulo[c] ?? c).join(', ')}
        </Texto>
      ) : null}
    </Cartao>
  );
}

function Editor({ pessoa, funcoes, aoFechar }: { pessoa: PessoaAcesso; funcoes: FuncaoFibras[]; aoFechar: () => void }) {
  const cores = useCores();
  const salvar = useSalvarAcesso();
  const [chaves, setChaves] = useState<string[]>(pessoa.acesso?.chaves ?? ['modulo.ver']);
  const [ativo, setAtivo] = useState(pessoa.acesso?.ativo ?? true);
  const [obs, setObs] = useState(pessoa.acesso?.observacao ?? '');

  function alternar(f: FuncaoFibras) {
    if (chaves.includes(f.chave)) {
      // Tirar uma função tira também as que dependem dela (como o servidor completa ao salvar).
      const fora = new Set([f.chave, ...funcoes.filter((x) => x.exige.includes(f.chave)).map((x) => x.chave)]);
      setChaves(chaves.filter((c) => !fora.has(c)));
    } else {
      setChaves(Array.from(new Set([...chaves, f.chave, ...f.exige])));
    }
  }

  async function enviar(corpo: Parameters<typeof salvar.mutateAsync>[0]) {
    try {
      const r = await salvar.mutateAsync(corpo);
      Alert.alert('Pronto', r.mensagem);
      aoFechar();
    } catch (e) {
      Alert.alert('Não deu certo', mensagemDoErro(e));
    }
  }

  return (
    <Modal visible animationType="slide" onRequestClose={aoFechar}>
      <Tela>
        <BarraDetalhe titulo={pessoa.nome} direita={<Botao titulo="Fechar" variante="fantasma" tamanho="sm" onPress={aoFechar} />} />
        <ScrollView contentContainerStyle={{ padding: 16, gap: 14, paddingBottom: 60 }}>
          <Texto variante="legenda" tom="suave">
            {[pessoa.setor, pessoa.email].filter(Boolean).join(' · ')}
          </Texto>
          {funcoes.map((f) => {
            const marcado = chaves.includes(f.chave);
            return (
              <Cartao key={f.chave} onPress={() => alternar(f)} acessibilidade={f.rotulo} style={{ padding: 12, gap: 4, borderWidth: 1, borderColor: marcado ? marca[500] : cores.bordaSuave }}>
                <View className="flex-row items-center gap-2">
                  <Texto variante="corpoForte" className="flex-1">
                    {f.rotulo}
                  </Texto>
                  <Chip rotulo={marcado ? 'Liberado' : 'Não'} ativo={marcado} onPress={() => alternar(f)} />
                </View>
                <Texto variante="legenda" tom="suave">
                  {f.descricao}
                </Texto>
              </Cartao>
            );
          })}
          <View className="flex-row items-center gap-3">
            <Texto variante="corpoForte" className="flex-1">
              Acesso ativo
            </Texto>
            <Switch value={ativo} onValueChange={setAtivo} trackColor={{ true: marca[500], false: cores.superficie3 }} />
          </View>
          <Campo rotulo="Observação" value={obs} onChangeText={setObs} maxLength={200} />
          <Botao titulo="Salvar acesso" icone="save-outline" carregando={salvar.isPending} desativado={!chaves.length} onPress={() => void enviar({ user: pessoa.id, permissoes: chaves, ativo, observacao: obs })} />
          {pessoa.acesso ? (
            <Botao
              titulo="Tirar acesso"
              icone="trash-outline"
              variante="perigo"
              desativado={salvar.isPending}
              onPress={() =>
                Alert.alert('Tirar o acesso a Fibras?', pessoa.nome, [
                  { text: 'Voltar', style: 'cancel' },
                  { text: 'Tirar', style: 'destructive', onPress: () => void enviar({ user: pessoa.id, remover: true }) },
                ])
              }
            />
          ) : null}
        </ScrollView>
      </Tela>
    </Modal>
  );
}
