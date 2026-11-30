/**
 * Lojas da Gestão de metas (/gestao-metas/lojas/): como cada loja aparece nas bases (PDV rede) e na
 * Vivo (PDV Vivo), outros nomes, o setor do portal, a região dos subtotais e a ordem. Editor muda uma
 * loja por vez e inclui loja nova — pela view do portal.
 */
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { Folha, Interruptor } from '@/components/modulos/agenda/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Campo, Cartao, Chip, Entrada, EstadoVazio, Icone, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { useLojasMetas, useNovaLojaMeta, useSalvarLojaMeta } from '@/hooks/modulos/gestao_metas';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { LojaMeta, TelaLojas } from '@/services/modulos/gestao_metas';

function FolhaLoja({ loja, tela, aoFechar }: { loja: LojaMeta; tela: TelaLojas; aoFechar: () => void }) {
  const salvar = useSalvarLojaMeta();
  const [nome, setNome] = useState(loja.nome);
  const [pdvVivo, setPdvVivo] = useState(loja.pdv_vivo);
  const [apelidos, setApelidos] = useState(loja.apelidos);
  const [setor, setSetor] = useState<number | null>(loja.setor_id);
  const [regiao, setRegiao] = useState(loja.regiao);
  const [ordem, setOrdem] = useState(String(loja.ordem));
  const [ativa, setAtiva] = useState(loja.ativa);
  const editor = tela.pode_editar;

  function gravar() {
    salvar.mutate(
      { id: loja.id, nome: nome.trim() || loja.nome, pdv_vivo: pdvVivo.trim(), apelidos: apelidos.trim(), setor_id: setor, regiao, ordem: Math.max(0, parseInt(ordem, 10) || 0), ativa },
      { onSuccess: (r) => (aoFechar(), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) },
    );
  }

  return (
    <Folha aberta titulo={loja.nome} aoFechar={aoFechar}>
      <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 12, gap: 14 }}>
        <Campo rotulo="PDV rede" value={nome} onChangeText={setNome} editable={editor} />
        <Campo rotulo="PDV Vivo" value={pdvVivo} onChangeText={setPdvVivo} editable={editor} />
        <Campo rotulo="Outros nomes" value={apelidos} onChangeText={setApelidos} editable={editor} ajuda="Separe por vírgula: como a loja aparece em outras bases." />
        <Seletor
          rotulo="Setor do portal"
          placeholder="—"
          itens={[{ id: 0, nome: '— sem setor' }, ...tela.setores]}
          valor={setor ?? 0}
          aoEscolher={(id) => setSetor(id || null)}
          desativado={!editor}
        />
        <View className="gap-1.5">
          <Texto variante="legenda" tom="suave">
            Região
          </Texto>
          <View className="flex-row flex-wrap gap-2">
            <Chip rotulo="—" ativo={!regiao} onPress={() => editor && setRegiao('')} />
            {tela.regioes.map((r) => (
              <Chip key={r.valor} rotulo={r.rotulo} ativo={regiao === r.valor} onPress={() => editor && setRegiao(r.valor)} />
            ))}
          </View>
        </View>
        <Campo rotulo="Ordem" value={ordem} onChangeText={setOrdem} keyboardType="number-pad" editable={editor} />
        <Interruptor rotulo="Ativa" ajuda="Loja desativada sai da tabela das competências." valor={ativa} aoMudar={setAtiva} desativado={!editor} />
        {editor ? <Botao titulo="Salvar loja" icone="checkmark" onPress={gravar} carregando={salvar.isPending} /> : null}
      </ScrollView>
    </Folha>
  );
}

export default function LojasMetas() {
  const cores = useCores();
  const { data, isPending, error, refetch, isRefetching } = useLojasMetas();
  const nova = useNovaLojaMeta();
  const [aberta, setAberta] = useState<number | null>(null);
  const [busca, setBusca] = useState('');
  const [novoNome, setNovoNome] = useState('');
  const termo = busca.trim().toLowerCase();
  const lojas = (data?.lojas ?? []).filter((l) => !termo || [l.nome, l.pdv_vivo, l.apelidos, l.setor ?? ''].join(' ').toLowerCase().includes(termo));
  const lojaAberta = data?.lojas.find((l) => l.id === aberta) ?? null;

  function incluir() {
    nova.mutate(novoNome, { onSuccess: (r) => (setNovoNome(''), Alert.alert('Pronto', r.mensagem)), onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) });
  }

  return (
    <TelaModulo titulo="Lojas" subtitulo="Como cada loja aparece nas bases e na Vivo" carregando={isPending} erro={data ? undefined : error} aoAtualizar={refetch} atualizando={isRefetching}>
      {data ? (
        <>
          <Texto variante="legenda" tom="suave">
            “Outros nomes” ajudam a reconhecer a loja em arquivos que a escrevem diferente. O nome do setor do portal e o nome Vivo do cadastro do setor já valem sozinhos.
          </Texto>
          {data.pode_editar ? (
            <Cartao style={{ padding: 16, gap: 10 }}>
              <Texto variante="titulo3">Incluir loja</Texto>
              <Campo placeholder="Nome como vem nas bases (PDV)" value={novoNome} onChangeText={setNovoNome} autoCapitalize="characters" />
              <Botao titulo="Incluir" icone="add" variante="secundario" onPress={incluir} carregando={nova.isPending} desativado={!novoNome.trim()} />
            </Cartao>
          ) : null}
          <Campo icone="search" placeholder="Buscar loja…" value={busca} onChangeText={setBusca} autoCorrect={false} />
          {lojas.length ? (
            lojas.map((l, i) => (
              <Entrada key={l.id} indice={i < 8 ? i : 0}>
                <Cartao onPress={() => setAberta(l.id)} acessibilidade={`Loja ${l.nome}`} style={{ padding: 14, gap: 4, opacity: l.ativa ? 1 : 0.6 }}>
                  <View className="flex-row items-center gap-2">
                    <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                      {l.nome}
                    </Texto>
                    {l.regiao ? <Selo texto={l.regiao} cor={marca[500]} ponto={false} /> : null}
                    {l.ativa ? null : <Selo texto="Inativa" cor="#6B7280" />}
                    <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
                  </View>
                  <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                    Vivo: {l.pdv_vivo || '—'} · Setor: {l.setor ?? '—'} · Ordem {l.ordem}
                  </Texto>
                  {l.apelidos ? (
                    <Texto variante="legenda" tom="fraco" numberOfLines={1}>
                      Outros nomes: {l.apelidos}
                    </Texto>
                  ) : null}
                </Cartao>
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="storefront-outline" titulo="Nenhuma loja" texto="Nada com essa busca." />
          )}
          {!data.pode_editar ? (
            <Texto variante="legenda" tom="fraco" style={{ color: estado.info }}>
              Seu acesso é de visualização.
            </Texto>
          ) : null}
          {lojaAberta ? <FolhaLoja key={lojaAberta.id} loja={lojaAberta} tela={data} aoFechar={() => setAberta(null)} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}
