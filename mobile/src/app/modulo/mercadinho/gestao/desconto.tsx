import { router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { CampoData, confirmar, dataDoIso, hojeIso, Interruptor, isoDaData, Marcavel } from '@/components/modulos/mercadinho/formulario';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Campo, Cartao, EsqueletoDetalhe, EstadoErro, Segmentado, Tela, Texto } from '@/components/ui';
import { useDesconto, useDescontos, useExcluirDesconto, useSalvarDesconto } from '@/hooks/modulos/mercadinho';
import { mensagemDoErro } from '@/services/api';
import type { CategoriaPremio, DadosDesconto, Desconto } from '@/services/modulos/mercadinho';

const VAZIO: DadosDesconto = {
  nome: '',
  codigo: '',
  descricao: '',
  tipo: 'PERCENTAGE',
  valor: '',
  minimo: '0',
  maximo: '',
  valido_de: '',
  valido_ate: '',
  max_usos: '',
  ativo: true,
  categorias: [],
};

/** Criar ou editar um código de desconto (prizes/discount_form.html). */
export default function FormularioDesconto() {
  const { id } = useLocalSearchParams<{ id?: string }>();
  const descontoId = Number(id) || 0;
  const existente = useDesconto(descontoId);
  if (descontoId && !existente.data) {
    return (
      <Tela>
        <BarraDetalhe titulo="Desconto" />
        <View style={{ padding: 20 }}>{existente.error ? <EstadoErro mensagem={mensagemDoErro(existente.error)} aoTentar={() => void existente.refetch()} /> : <EsqueletoDetalhe />}</View>
      </Tela>
    );
  }
  return <Formulario descontoId={descontoId} d={existente.data} />;
}

function inicial(d: Desconto | undefined): DadosDesconto {
  if (!d) return { ...VAZIO };
  return {
    nome: d.nome,
    codigo: d.codigo,
    descricao: d.descricao,
    tipo: d.tipo,
    valor: String(d.valor ?? ''),
    minimo: String(d.minimo ?? 0),
    maximo: d.maximo != null ? String(d.maximo) : '',
    valido_de: d.valido_de ?? '',
    valido_ate: d.valido_ate ?? '',
    max_usos: d.max_usos != null ? String(d.max_usos) : '',
    ativo: d.ativo,
    categorias: d.categorias.map((c) => c.id),
  };
}

function Formulario({ descontoId, d }: { descontoId: number; d: (Desconto & { categorias_disponiveis: CategoriaPremio[] }) | undefined }) {
  const lista = useDescontos('active'); // traz as categorias para o formulário novo
  const salvar = useSalvarDesconto(descontoId || null);
  const excluir = useExcluirDesconto();
  const [f, setF] = useState<DadosDesconto>(() => inicial(d));
  const [de, setDe] = useState(() => dataDoIso(d?.valido_de ?? hojeIso()));
  const [ate, setAte] = useState(() => dataDoIso(d?.valido_ate ?? hojeIso(30)));

  const mudar = <K extends keyof DadosDesconto>(k: K, v: DadosDesconto[K]) => setF((a) => ({ ...a, [k]: v }));
  const categorias = d?.categorias_disponiveis ?? lista.data?.pages[0]?.categorias ?? [];

  function enviar() {
    if (!f.nome.trim() || !f.codigo.trim() || !f.valor.trim()) return Alert.alert('Desconto', 'Nome, código e valor são obrigatórios.');
    if (!isoDaData(de) || !isoDaData(ate)) return Alert.alert('Desconto', 'Confira as datas de validade (DD/MM/AAAA).');
    salvar.mutate(
      { ...f, valido_de: isoDaData(de), valido_ate: isoDaData(ate) },
      { onSuccess: (r) => Alert.alert('Desconto salvo', r.mensagem, [{ text: 'OK', onPress: () => router.back() }]), onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)) },
    );
  }

  return (
    <Tela>
      <BarraDetalhe
        direita={
          descontoId ? (
            <BotaoIcone
              icone="trash-outline"
              rotulo="Excluir desconto"
              onPress={() =>
                confirmar('Excluir desconto', 'O código deixa de existir. Se algum resgate usou, ele não pode ser excluído (só desativado).', 'Excluir', () =>
                  excluir.mutate(descontoId, { onSuccess: () => router.back(), onError: (e) => Alert.alert('Não deu para excluir', mensagemDoErro(e)) }),
                )
              }
            />
          ) : undefined
        }
      />
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={{ paddingBottom: 60 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
          <CabecalhoGrande titulo={descontoId ? 'Editar desconto' : 'Novo desconto'} subtitulo="Gestão do Mercadinho" />
          <View style={{ paddingHorizontal: 20, gap: 16 }}>
            <Campo rotulo="Nome *" value={f.nome} onChangeText={(v) => mudar('nome', v)} maxLength={200} />
            <Campo rotulo="Código *" autoCapitalize="characters" autoCorrect={false} value={f.codigo} onChangeText={(v) => mudar('codigo', v.toUpperCase())} maxLength={50} />
            <Campo rotulo="Descrição" value={f.descricao} onChangeText={(v) => mudar('descricao', v)} multiline />
            <Segmentado
              opcoes={[
                { valor: 'PERCENTAGE', rotulo: 'Porcentagem' },
                { valor: 'FIXED', rotulo: 'Valor fixo (C$)' },
              ]}
              valor={f.tipo}
              aoMudar={(v) => mudar('tipo', v)}
            />
            <View className="flex-row gap-3">
              <View className="flex-1">
                <Campo rotulo={f.tipo === 'PERCENTAGE' ? 'Desconto (%) *' : 'Desconto (C$) *'} keyboardType="decimal-pad" value={f.valor} onChangeText={(v) => mudar('valor', v)} />
              </View>
              <View className="flex-1">
                <Campo rotulo="Compra mínima (C$)" keyboardType="decimal-pad" value={f.minimo} onChangeText={(v) => mudar('minimo', v)} />
              </View>
            </View>
            <View className="flex-row gap-3">
              {f.tipo === 'PERCENTAGE' ? (
                <View className="flex-1">
                  <Campo rotulo="Desconto máximo (C$)" keyboardType="decimal-pad" value={f.maximo} onChangeText={(v) => mudar('maximo', v)} />
                </View>
              ) : null}
              <View className="flex-1">
                <Campo rotulo="Máximo de usos" placeholder="Sem limite" keyboardType="number-pad" value={f.max_usos} onChangeText={(v) => mudar('max_usos', v.replace(/\D/g, ''))} />
              </View>
            </View>
            <CampoData rotulo="Válido de *" valor={de} aoMudar={setDe} atalhos={[0]} />
            <CampoData rotulo="Válido até *" valor={ate} aoMudar={setAte} atalhos={[30, 90]} />
            {descontoId ? <Interruptor rotulo="Ativo" valor={f.ativo} aoMudar={(v) => mudar('ativo', v)} /> : null}
            {categorias.length ? (
              <Cartao style={{ padding: 16, gap: 4 }}>
                <Texto variante="corpoForte">Categorias</Texto>
                <Texto variante="legenda" tom="fraco">
                  Nenhuma marcada = vale para todos os prêmios.
                </Texto>
                {categorias.map((c) => (
                  <Marcavel
                    key={c.id}
                    rotulo={c.nome}
                    marcado={f.categorias.includes(c.id)}
                    aoMudar={(v) => mudar('categorias', v ? [...f.categorias, c.id] : f.categorias.filter((x) => x !== c.id))}>
                    <Texto>{c.nome}</Texto>
                  </Marcavel>
                ))}
              </Cartao>
            ) : null}
            <Botao titulo={descontoId ? 'Salvar alterações' : 'Criar desconto'} icone="checkmark" tamanho="lg" carregando={salvar.isPending} onPress={enviar} />
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
