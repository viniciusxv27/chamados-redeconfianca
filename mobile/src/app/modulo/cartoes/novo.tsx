import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { SeletorOpcao } from '@/components/modulos/cartoes/pecas';
import { Botao, Campo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useAcaoCartoes, useOpcoesCartoes } from '@/hooks/modulos/cartoes';
import { cartoes, type NovoCartao } from '@/services/modulos/cartoes';

const MESES = Array.from({ length: 12 }, (_, i) => ({ valor: String(i + 1), rotulo: String(i + 1).padStart(2, '0') }));

/** Novo cartão (/cartoes/novo/): só quem cuida dos cartões. A validação é a da web. */
export default function NovoCartaoTela() {
  const opcoes = useOpcoesCartoes();
  const [c, setC] = useState<NovoCartao>({ apelido: '', first4: '', last4: '', responsavel: null, bandeira: '', validade_mes: '', validade_ano: '' });
  const [erros, setErros] = useState<string[]>([]);
  const criar = useAcaoCartoes(cartoes.criar);
  const ano = opcoes.data?.ano_atual ?? new Date().getFullYear();
  const anos = Array.from({ length: 12 }, (_, i) => ({ valor: String(ano + i), rotulo: String(ano + i) }));
  const mudar = (campo: keyof NovoCartao) => (v: string | number | null) => setC((x) => ({ ...x, [campo]: v }));

  function salvar() {
    setErros([]);
    criar.mutate(c, {
      onSuccess: (r) => {
        Alert.alert('Pronto', r.mensagem);
        router.replace(`/modulo/cartoes/${r.cartao.id}` as Href);
      },
      // A web junta os erros com " · " (até 3): um por linha aqui.
      onError: (e) => setErros(mensagemDoErro(e).split(' · ')),
    });
  }

  return (
    <TelaModulo titulo="Novo cartão" subtitulo="Cartão corporativo e o responsável por ele" carregando={opcoes.isPending} erro={opcoes.error} aoAtualizar={() => void opcoes.refetch()}>
      <View className="gap-4">
        <Campo rotulo="Apelido (opcional)" placeholder="Ex.: Compras do escritório" value={c.apelido} onChangeText={mudar('apelido')} maxLength={60} />
        <View className="flex-row gap-3">
          <View style={{ flex: 1 }}>
            <Campo rotulo="4 primeiros dígitos" keyboardType="number-pad" maxLength={4} value={c.first4} onChangeText={(v) => mudar('first4')(v.replace(/\D/g, ''))} />
          </View>
          <View style={{ flex: 1 }}>
            <Campo rotulo="4 últimos dígitos" keyboardType="number-pad" maxLength={4} value={c.last4} onChangeText={(v) => mudar('last4')(v.replace(/\D/g, ''))} />
          </View>
        </View>
        <SeletorOpcao rotulo="Bandeira" placeholder="Escolha a bandeira" opcoes={opcoes.data?.bandeiras ?? []} valor={c.bandeira} aoEscolher={mudar('bandeira')} />
        <View className="flex-row gap-3">
          <View style={{ flex: 1 }}>
            <SeletorOpcao rotulo="Mês de validade" placeholder="Mês" opcoes={MESES} valor={c.validade_mes} aoEscolher={mudar('validade_mes')} />
          </View>
          <View style={{ flex: 1 }}>
            <SeletorOpcao rotulo="Ano de validade" placeholder="Ano" opcoes={anos} valor={c.validade_ano} aoEscolher={mudar('validade_ano')} />
          </View>
        </View>
        <Seletor
          rotulo="Responsável"
          placeholder="Quem usa o cartão"
          itens={(opcoes.data?.pessoas ?? []).map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }))}
          valor={c.responsavel}
          aoEscolher={(id) => mudar('responsavel')(id)}
        />
        {erros.map((e) => (
          <Texto key={e} variante="legenda" tom="perigo">
            {e}
          </Texto>
        ))}
        <Botao titulo="Criar cartão" icone="checkmark-circle-outline" carregando={criar.isPending} onPress={salvar} />
      </View>
    </TelaModulo>
  );
}
