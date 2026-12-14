import { router } from 'expo-router';
import { useState } from 'react';
import { Alert } from 'react-native';

import { AvisoErro } from '@/components/chamados/folha';
import { TelaModulo } from '@/components/modulos/comum';
import { SeletorTexto } from '@/components/modulos/vendas/filtros';
import { CampoDinheiro } from '@/components/modulos/vendas/lancar/pecas';
import { Botao, Campo } from '@/components/ui';
import { useCategoriasPreco, useRecarregarPrecos } from '@/hooks/modulos/vendas_gestao';
import { mensagemDoErro } from '@/services/api';
import { gestao } from '@/services/modulos/vendas_gestao';

/** /vendas/precos/novo/: cadastra um produto à mão na tabela de preços. */
export default function NovoProduto() {
  const q = useCategoriasPreco();
  const recarregar = useRecarregarPrecos();
  const [c, setC] = useState({ categoria: '', nome: '', plano: '', sistema: '', grupamento: '', cod_sap: '', cod_sistema: '', valor: '' });
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const por = (k: keyof typeof c) => (v: string) => setC((a) => ({ ...a, [k]: v }));

  async function salvar() {
    setSalvando(true);
    setErro(null);
    try {
      const r = await gestao.criarProduto(c);
      recarregar();
      Alert.alert('Pronto', r.mensagem);
      router.back();
    } catch (e) {
      setErro(mensagemDoErro(e));
    } finally {
      setSalvando(false);
    }
  }

  return (
    <TelaModulo titulo="Cadastrar produto" subtitulo="Tabela de preços" carregando={q.isPending} erro={q.isError && !q.data ? q.error : undefined}>
      <SeletorTexto rotulo="Categoria" todos={null} opcoes={(q.data ?? []).map((x) => ({ valor: x, rotulo: x }))} valor={c.categoria} aoMudar={por('categoria')} />
      <Campo rotulo="Nome do produto" value={c.nome} onChangeText={por('nome')} maxLength={200} />
      <CampoDinheiro rotulo="Valor" valor={c.valor} aoMudar={por('valor')} />
      <Campo rotulo="Plano" value={c.plano} onChangeText={por('plano')} />
      <Campo rotulo="Sistema" value={c.sistema} onChangeText={por('sistema')} />
      <Campo rotulo="Grupamento" value={c.grupamento} onChangeText={por('grupamento')} />
      <Campo rotulo="Código SAP (SKU)" value={c.cod_sap} onChangeText={por('cod_sap')} autoCorrect={false} />
      <Campo rotulo="Código do sistema" value={c.cod_sistema} onChangeText={por('cod_sistema')} autoCorrect={false} />
      <AvisoErro mensagem={erro} />
      <Botao titulo="Cadastrar" icone="add-circle-outline" carregando={salvando} desativado={!c.categoria || !c.nome.trim() || !c.valor} onPress={() => void salvar()} />
    </TelaModulo>
  );
}
