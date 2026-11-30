/**
 * Criar ou editar uma carteira (servicos.salvar_carteira): nome, coordenação (usuário ou texto), ordem e
 * lojas. Uma loja fica numa carteira só: marcar aqui tira da outra. Excluir devolve as lojas para "sem carteira".
 */
import { router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { Marcavel } from '@/components/modulos/quadro_hc/formulario';
import { BarraDetalhe, Botao, Campo, EsqueletoLista, EstadoErro, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useCarteirasHC, useExcluirCarteira, useSalvarCarteira } from '@/hooks/modulos/quadro_hc';
import { mensagemDoErro } from '@/services/api';
import type { CarteiraEdicao, Carteiras } from '@/services/modulos/quadro_hc';

function semAcento(t: string) {
  return t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
}

export default function CarteiraHC() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { data, isPending, isError, error, refetch } = useCarteirasHC();
  const carteira = data?.carteiras.find((c) => String(c.id) === id) ?? null;
  return (
    <Tela>
      <BarraDetalhe titulo={id === 'nova' ? 'Nova carteira' : 'Carteira'} />
      {isPending ? (
        <View className="px-5 pt-2">
          <EsqueletoLista quantos={5} />
        </View>
      ) : isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} />
      ) : !data.pode_gerenciar ? (
        <EstadoErro mensagem="Seu acesso ao Quadro de HC é só para ver." />
      ) : id !== 'nova' && !carteira ? (
        <EstadoErro mensagem="Carteira não encontrada." />
      ) : (
        <Formulario dados={data} carteira={carteira} />
      )}
    </Tela>
  );
}

function Formulario({ dados, carteira }: { dados: Carteiras; carteira: CarteiraEdicao | null }) {
  const [nome, setNome] = useState(carteira?.nome ?? '');
  const [coordenador, setCoordenador] = useState(carteira?.coordenador ?? 0);
  const [coordTexto, setCoordTexto] = useState(carteira?.coordenador_nome ?? '');
  const [ordem, setOrdem] = useState(String(carteira?.ordem ?? Math.max(0, ...dados.carteiras.map((c) => c.ordem)) + 1));
  const [lojas, setLojas] = useState<number[]>(carteira?.lojas.map((l) => l.id) ?? []);
  const [busca, setBusca] = useState('');
  const salvar = useSalvarCarteira();
  const excluir = useExcluirCarteira();

  const coordenadores = useMemo(() => [{ id: 0, nome: 'Sem usuário (escrever o nome)' }, ...dados.coordenadores.map((c) => ({ id: c.id, nome: c.nome, detalhe: c.cargo }))], [dados.coordenadores]);
  const nomeCarteira = useMemo(() => new Map(dados.carteiras.map((c) => [c.id, c.nome])), [dados.carteiras]);
  const visiveis = useMemo(() => {
    const termo = semAcento(busca.trim());
    const lista = termo ? dados.lojas.filter((l) => semAcento(l.nome).includes(termo)) : dados.lojas;
    // As marcadas primeiro.
    return [...lista].sort((a, b) => Number(lojas.includes(b.id)) - Number(lojas.includes(a.id)));
  }, [busca, dados.lojas, lojas]);

  function enviar() {
    salvar.mutate(
      { id: carteira?.id ?? null, nome: nome.trim(), coordenador: coordenador || null, coordenador_nome: coordenador ? '' : coordTexto.trim(), ordem: Number(ordem) || 0, lojas },
      {
        onSuccess: (r) => {
          Alert.alert('Quadro de HC', r.msg ?? 'Carteira salva.');
          router.back();
        },
      },
    );
  }

  function confirmarExcluir() {
    if (!carteira) return;
    Alert.alert(`Excluir a carteira ${carteira.nome}?`, 'As lojas voltam para "sem carteira".', [
      { text: 'Voltar', style: 'cancel' },
      { text: 'Excluir', style: 'destructive', onPress: () => excluir.mutate(carteira.id, { onSuccess: () => router.back() }) },
    ]);
  }

  return (
    <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
        <Campo rotulo="Nome" placeholder="Ex.: GRANDE VITÓRIA" value={nome} onChangeText={setNome} maxLength={120} />
        <Seletor rotulo="Coordenação" placeholder="Escolha" itens={coordenadores} valor={coordenador} aoEscolher={setCoordenador} />
        {!coordenador ? <Campo rotulo="Nome da coordenação" placeholder="Quando não há usuário ligado" value={coordTexto} onChangeText={setCoordTexto} maxLength={120} /> : null}
        <Campo rotulo="Ordem" keyboardType="number-pad" value={ordem} onChangeText={(v) => setOrdem(v.replace(/\D/g, '').slice(0, 4))} />

        <View className="gap-2">
          <Texto variante="rotulo" tom="suave">
            Lojas · {lojas.length} marcada(s)
          </Texto>
          <Campo icone="search" placeholder="Buscar loja" value={busca} onChangeText={setBusca} autoCorrect={false} />
          {visiveis.map((l) => {
            const outra = l.carteira && l.carteira !== carteira?.id ? nomeCarteira.get(l.carteira) : null;
            const marcada = lojas.includes(l.id);
            return (
              <Marcavel key={l.id} rotulo={l.nome} marcado={marcada} aoMudar={(v) => setLojas(v ? [...lojas, l.id] : lojas.filter((x) => x !== l.id))}>
                <Texto variante="corpo">{l.nome}</Texto>
                {outra ? (
                  <Texto variante="legenda" tom="fraco">
                    {marcada ? `Sai da carteira ${outra}` : `Hoje na carteira ${outra}`}
                  </Texto>
                ) : null}
              </Marcavel>
            );
          })}
        </View>

        {salvar.isError || excluir.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(salvar.error ?? excluir.error)}
          </Texto>
        ) : null}
        <Botao titulo="Salvar carteira" icone="checkmark" carregando={salvar.isPending} onPress={enviar} />
        {carteira ? <Botao titulo="Excluir carteira" variante="fantasma" icone="trash-outline" carregando={excluir.isPending} onPress={confirmarExcluir} /> : null}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
