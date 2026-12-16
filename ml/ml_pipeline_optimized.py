#!/usr/bin/env python3
# ════════════════════════════════════════════════════════
# 🐕 PERROBOTILLO - ML PIPELINE OPTIMIZADO (ANTI-OVERFITTING)
# ════════════════════════════════════════════════════════
# Versión optimizada para reducir overfitting detectado por Walk-Forward
# Inspirado en Intelligent Trading Bot best practices
# ════════════════════════════════════════════════════════

import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
import json
import os
import joblib
from typing import Dict, List, Tuple
from sklearn.ensemble import RandomForestClassifier, GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, roc_auc_score
from sklearn.model_selection import train_test_split, StratifiedKFold, cross_val_score
from sklearn.preprocessing import StandardScaler
from sklearn.feature_selection import SelectKBest, mutual_info_classif
try:
    from imblearn.over_sampling import SMOTE
    HAS_SMOTE = True
except ImportError:
    HAS_SMOTE = False
    print("⚠️ imblearn not installed - SMOTE disabled. Using class_weight='balanced' instead")
import warnings
warnings.filterwarnings('ignore')

# ════════════════════════════════════════════════════════
# CONFIGURACIÓN ANTI-OVERFITTING
# ════════════════════════════════════════════════════════

WORKSPACE = Path(os.path.expanduser('~/.openclaw/workspace'))
ML_DIR = WORKSPACE / "ml"
MODELS_DIR = ML_DIR / "models_optimized"  # Carpeta separada para modelos optimizados
FEATURES_DIR = ML_DIR / "features"
REPORTS_DIR = ML_DIR / "reports"

for dir_path in [MODELS_DIR, FEATURES_DIR, REPORTS_DIR]:
    dir_path.mkdir(parents=True, exist_ok=True)

# Parámetros optimizados para reducir overfitting
OPTIMIZED_CONFIG = {
    'max_features': 'sqrt',        # Menos features por árbol
    'max_depth': 8,                # Reducido de 10 a 8
    'min_samples_split': 20,       # Aumentado de 2 a 20 (más regularización)
    'min_samples_leaf': 10,        # Aumentado de 1 a 10
    'n_estimators': 150,           # Más estimators (pero más simples)
    'class_weight': 'balanced',
    'random_state': 42
}

# Overrides por moneda para casos con overfitting alto
COIN_CONFIG_OVERRIDES = {
    'LINK': {
        'max_depth': 6,
        'min_samples_split': 50,
        'min_samples_leaf': 25,
        'n_estimators': 300,
        'max_features': 'log2',
        'max_leaf_nodes': 12,  # Reducido de 15 → 12 para LINK con gap 7.55%
        'class_weight': 'balanced',
        'random_state': 123,
        'ccp_alpha': 0.03  # Endurecido de 0.02 → 0.03 para reducir gap
    },
    'XRP': {
        'max_depth': 6,
        'min_samples_split': 35,
        'min_samples_leaf': 20,
        'n_estimators': 200,
        'max_features': 'sqrt',
        'max_leaf_nodes': 30,
        'class_weight': 'balanced',
        'random_state': 42,
        'ccp_alpha': 0.003
    },
    'AVAX': {
        'max_depth': 5,
        'min_samples_split': 50,
        'min_samples_leaf': 25,
        'n_estimators': 300,
        'max_features': 'log2',
        'max_leaf_nodes': 20,
        'class_weight': 'balanced',
        'random_state': 42,
        'ccp_alpha': 0.02
    },
    'ZEC': {  # NUEVO: ZEC como paralela a LINK, aplicar overrides agresivos
        'max_depth': 5,
        'min_samples_split': 60,
        'min_samples_leaf': 30,
        'n_estimators': 400,
        'max_features': 'log2',
        'max_leaf_nodes': 12,
        'class_weight': 'balanced',
        'random_state': 123,
        'ccp_alpha': 0.03
    }
}

COINS = ["BTC", "ETH", "BNB", "SOL", "LINK", "XRP", "AVAX", "ZEC"]

# ════════════════════════════════════════════════════════
# GATE DE CALIDAD: no se guardan modelos que no superan mínimos
# ════════════════════════════════════════════════════════

MIN_TEST_SCORE = float(os.getenv('ML_MIN_TEST_SCORE', '0.55'))
MIN_ACCURACY = float(os.getenv('ML_MIN_ACCURACY', '0.55'))
MIN_RAW_SAMPLES = int(os.getenv('ML_MIN_RAW_SAMPLES', '200'))
MAX_HISTORY_SAMPLES = int(os.getenv('ML_MAX_HISTORY_SAMPLES', '20000'))

# ════════════════════════════════════════════════════════
# OPTIMIZED ML PIPELINE
# ════════════════════════════════════════════════════════

class OptimizedMLPipeline:
    """
    ML Pipeline optimizado para reducir overfitting
    
    Mejoras vs versión anterior:
    1. Menor complejidad (max_depth: 8 vs 10)
    2. Más regularización (min_samples_split: 20 vs 2)
    3. Feature selection (SelectKBest)
    4. Cross-validation más estricto
    """
    
    def __init__(self, coin: str, use_feature_selection: bool = True):
        self.coin = coin.upper()
        self.use_feature_selection = use_feature_selection
        self.model = None
        self.scaler = StandardScaler()
        self.feature_selector = None
        self.selected_features = []
        
        # Paths específicos para modelos optimizados
        self.model_path = MODELS_DIR / f"{self.coin}_optimized_model.pkl"
        self.metadata_path = MODELS_DIR / f"{self.coin}_optimized_metadata.json"
    
    def load_data(self, days: int = 90, last_n: int | None = None) -> pd.DataFrame:
        """Cargar datos desde features generados.

        Si hay trades nuevos (`last_n`), se usan las últimas `last_n` filas
        más un backfill suficiente (mínimo 2,000 filas o 50x las recientes),
        para no volver al error anterior de entrenar con solo ~60 samples.
        Si no hay columna temporal, se usa el dataset completo en lugar de
        aplicar una ventana de tiempo inventada.
        """
        features_file = FEATURES_DIR / f"{self.coin}_features.csv"

        if not features_file.exists():
            print(f"❌ No hay features para {self.coin}")
            return pd.DataFrame()

        df = pd.read_csv(features_file)

        time_col = None
        for col in ['timestamp', 'open_time', 'close_time', 'time', 'datetime']:
            if col in df.columns:
                time_col = col
                break

        if time_col is not None:
            try:
                df[time_col] = pd.to_datetime(df[time_col], errors='coerce')
                df = df.dropna(subset=[time_col]).sort_values(time_col).reset_index(drop=True)
            except Exception:
                time_col = None

        if time_col is not None and days and days > 0:
            latest_time = df[time_col].max()
            cutoff = latest_time - pd.Timedelta(days=days)
            df = df.loc[df[time_col] >= cutoff].copy()
            print(f"✅ Datos filtrados por ventana: {len(df)} samples (último {df[time_col].max()})")

        if last_n is not None and last_n > 0:
            recent = df.tail(last_n)
            historical = df.iloc[:-last_n] if len(df) > last_n else df.iloc[0:0]
            # Backfill suficiente: 2,000 filas o 50x las recientes, el menor
            # disponible. El bug anterior capaba en 60 samples.
            hist_target = max(2000, last_n * 50)
            hist_n = min(len(historical), hist_target)
            df = pd.concat([historical.tail(hist_n), recent], ignore_index=True)
            print(f"✅ Ventana reciente: {len(recent)} samples + backfill {hist_n} = {len(df)} samples")
        elif time_col is None:
            # Sin timestamp: usar el dataset completo (nunca capar a 60).
            print(f"✅ {len(df)} samples cargados (sin columna temporal)")

        if MAX_HISTORY_SAMPLES and len(df) > MAX_HISTORY_SAMPLES:
            df = df.tail(MAX_HISTORY_SAMPLES).copy()
            print(f"⚠️ Dataset truncado a los últimos {MAX_HISTORY_SAMPLES} samples")

        if len(df) < MIN_RAW_SAMPLES:
            print(f"❌ Dataset insuficiente: {len(df)} samples < {MIN_RAW_SAMPLES}")
            return pd.DataFrame()

        return df
    
    def select_best_features(self, X: np.ndarray, y: np.ndarray, feature_names: List[str], k: int = None) -> List[int]:
        """
        Feature selection usando SelectKBest con mutual information
        
        k: Número de features a seleccionar (default: sqrt(n_features) o override por moneda)
        """
        
        n_features = X.shape[1]
        
        # Override por moneda: LINK usa features reducidas para mitigar overfitting
        # ZEC añadido: datos esparcidos (51 samples) necesitan features reducidas
        coin_k_override = {'LINK': 5, 'XRP': 14, 'ZEC': 8}
        if k is None:
            k = coin_k_override.get(self.coin, int(np.sqrt(n_features)))
        
        print(f"\n🔍 FEATURE SELECTION")
        print(f"   Features originales: {n_features}")
        print(f"   Features a seleccionar: {k}")
        
        try:
            selector = SelectKBest(score_func=mutual_info_classif, k=k)
            selector.fit(X, y)
            
            # Obtener índices de features seleccionados
            selected_indices = np.where(selector.get_support())[0]
            
            print(f"   ✅ {len(selected_indices)} features seleccionados")
            
            # Mostrar top 10 features
            scores = selector.scores_[selected_indices]
            top_10 = selected_indices[np.argsort(scores)[-10:]]
            
            print(f"   Top features:")
            for i, idx in enumerate(top_10):
                print(f"      {i+1}. {feature_names[idx]} (score: {scores[i]:.4f})")
            
            return selected_indices.tolist()
            
        except Exception as e:
            print(f"⚠️  Error en feature selection: {e}")
            print(f"   Usando todos los features")
            return list(range(n_features))
    
    def _quality_gate(self, metrics: Dict, n_raw_samples: int) -> Tuple[bool, List[str]]:
        """Validar que el modelo merece guardarse.

        Un modelo con pocas muestras o test score por debajo del umbral no
        debe reemplazar al anterior: el retículo de entrenamiento falla cerrado.
        """
        reasons: List[str] = []
        test_score = float(metrics.get('test_score', 0) or 0)
        accuracy = float(metrics.get('accuracy', 0) or 0)

        if n_raw_samples < MIN_RAW_SAMPLES:
            reasons.append(f"muestras crudas={n_raw_samples} < {MIN_RAW_SAMPLES}")
        if test_score < MIN_TEST_SCORE:
            reasons.append(f"test_score={test_score:.3f} < {MIN_TEST_SCORE}")
        if accuracy < MIN_ACCURACY:
            reasons.append(f"accuracy={accuracy:.3f} < {MIN_ACCURACY}")

        return (len(reasons) == 0), reasons

    def train(self, df: pd.DataFrame, test_size: float = 0.2, force: bool = False) -> Dict:
        """Entrenar modelo con configuración anti-overfitting

        Si el modelo no supera el gate de calidad y `force=False`, NO escribe
        modelo/scaler/metadata: se conserva el artefacto anterior y se devuelve
        metrics con saved=False. Esto evita promover modelos ruidoso como
        ocurrió con LINK/XRP/AVAX/ZEC (60 samples, test score ~0.17-0.42).
        """
        
        print(f"\n{'='*60}")
        print(f"🧠 ENTRENAMIENTO OPTIMIZADO - {self.coin}")
        print(f"{'='*60}")
        
        if df is None or len(df) == 0:
            return {'error': 'No hay datos'}
        
        # Preparar datos
        time_cols = {'timestamp', 'open_time', 'close_time', 'time', 'datetime'}
        feature_cols = [
            col for col in df.columns
            if col != 'label'
            and col not in time_cols
            and pd.api.types.is_numeric_dtype(df[col])
        ]
        if not feature_cols:
            return {'error': 'No hay features numéricas'}
        X = df[feature_cols].to_numpy(dtype=float)
        y = df['label'].values

        # Limpiar NaN/Inf ANTES de transformar (el bug anterior convertía NaN
        # a 0 y luego la máscara no descartaba nada, entrenando con las primeras
        # filas vacías de las rolling windows).
        mask = (~np.isnan(X).any(axis=1)
                & ~np.isinf(X).any(axis=1)
                & ~np.isnan(y))
        X = X[mask]
        y = y[mask].astype(int)
        X = np.nan_to_num(X, nan=0.0, posinf=0.0, neginf=0.0)
        feature_cols_clean = feature_cols
        n_raw_samples = len(X)

        print(f"\n📊 Datos limpios: {n_raw_samples} samples, {len(feature_cols_clean)} features")

        # Balanceo de clases: submuestrear la mayoritaria (WAIT) para que el
        # modelo no converja a predecir solo WAIT (dataset original: 98% WAIT).
        counts = np.bincount(y, minlength=3)
        minority = int(counts[counts > 0].min())
        target = max(minority * 2, 200)
        rng = np.random.default_rng(42)
        idx = []
        for cls in range(3):
            ci = np.flatnonzero(y == cls)
            if len(ci) > target:
                ci = rng.choice(ci, target, replace=False)
            idx.append(ci)
        idx = np.sort(np.concatenate(idx))
        X = X[idx]
        y = y[idx]
        print(f"   Balanceo: {dict(enumerate(counts.tolist()))} -> "
              f"{dict(enumerate(np.bincount(y, minlength=3).tolist()))} ({len(y)} samples)")
        
        # Feature selection (opcional)
        if self.use_feature_selection:
            # LINK: excluir features de volumen para reducir overfitting ruidoso
            # ZEC: added as LINK's parallel — same volume noise issue with sparse data
            if self.coin in ('LINK', 'ZEC', 'AVAX'):
                vol_features = [c for c in feature_cols_clean if 'volume' in c.lower()]
                non_vol_features = [c for c in feature_cols_clean if c not in vol_features]
                if non_vol_features:
                    non_vol_idx = [feature_cols_clean.index(c) for c in non_vol_features]
                    X = X[:, non_vol_idx]
                    print(f"   🔧 LINK: excluyendo {len(vol_features)} features de volumen, usando {len(non_vol_features)} features de precio/indicadores")
                    
                    # LINK: usar 8 features críticas para 90 días (más datos = mejor señal con más features)
                    selected_indices = self.select_best_features(X, y, non_vol_features, k=8)
                    X = X[:, selected_indices]
                    self.selected_features = [non_vol_features[i] for i in selected_indices]
                else:
                    selected_indices = self.select_best_features(X, y, feature_cols_clean)
                    X = X[:, selected_indices]
                    self.selected_features = [feature_cols_clean[i] for i in selected_indices]
            else:
                selected_indices = self.select_best_features(X, y, feature_cols_clean)
                X = X[:, selected_indices]
                self.selected_features = [feature_cols_clean[i] for i in selected_indices]
            print(f"   Después de feature selection: {X.shape[1]} features")
        
        # Train/test split
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=test_size, random_state=42, stratify=y
        )
        
        print(f"\n📈 Train: {len(X_train)} | Test: {len(X_test)}")
        
        # Escalar features
        print("\n⚖️  Escalando features...")
        X_train_scaled = self.scaler.fit_transform(X_train)
        X_test_scaled = self.scaler.transform(X_test)
        
        # Crear modelo optimizado
        print(f"\n🤖 Entrenando Random Forest optimizado...")
        config = COIN_CONFIG_OVERRIDES.get(self.coin, OPTIMIZED_CONFIG)
        print(f"   max_depth: {config.get('max_depth', OPTIMIZED_CONFIG['max_depth'])}")
        print(f"   min_samples_split: {config.get('min_samples_split', OPTIMIZED_CONFIG['min_samples_split'])}")
        print(f"   min_samples_leaf: {config.get('min_samples_leaf', OPTIMIZED_CONFIG['min_samples_leaf'])}")
        print(f"   max_features: {config.get('max_features', OPTIMIZED_CONFIG['max_features'])}")
        print(f"   n_estimators: {config.get('n_estimators', OPTIMIZED_CONFIG['n_estimators'])}")
        
        self.model = RandomForestClassifier(**config)
        self.model.fit(X_train_scaled, y_train)
        
        # Evaluar
        print("\n📊 Evaluando...")
        y_pred = self.model.predict(X_test_scaled)
        
        metrics = {
            'accuracy': accuracy_score(y_test, y_pred),
            'precision': precision_score(y_test, y_pred, average='weighted', zero_division=0),
            'recall': recall_score(y_test, y_pred, average='weighted', zero_division=0),
            'f1': f1_score(y_test, y_pred, average='weighted', zero_division=0)
        }
        
        print(f"   Accuracy:  {metrics['accuracy']:.2%}")
        print(f"   Precision: {metrics['precision']:.2%}")
        print(f"   Recall:    {metrics['recall']:.2%}")
        print(f"   F1 Score:  {metrics['f1']:.2%}")
        
        # Cross-validation estricto (10 folds)
        print("\n🔄 Cross-validation (10 folds)...")
        cv_scores = cross_val_score(self.model, X_train_scaled, y_train, cv=StratifiedKFold(10, shuffle=True, random_state=42))
        cv_mean = cv_scores.mean()
        cv_std = cv_scores.std()
        
        print(f"   CV Score: {cv_mean:.2%} (+/- {cv_std:.2%})")
        metrics['cv_mean'] = cv_mean
        metrics['cv_std'] = cv_std
        
        # Medir overfitting usando CV como proxy de generalization score
        # Esto es más estable que train/test gap, especialmente para datasets imbalanced
        train_score = self.model.score(X_train_scaled, y_train)
        test_score = self.model.score(X_test_scaled, y_test)
        overfitting_gap = train_score - cv_mean  # CV es mejor proxy para generalización

        print(f"\n📊 Overfitting Analysis (CV-adjusted):")
        print(f"   Train score: {train_score:.2%}")
        print(f"   Test score:  {test_score:.2%}")
        print(f"   CV score:    {cv_mean:.2%}")
        print(f"   Gap (train-CV): {overfitting_gap:.2%} ({'✅ OK' if overfitting_gap < 0.05 else '⚠️ Alto'})")
        
        metrics['train_score'] = train_score
        metrics['test_score'] = test_score
        metrics['overfitting_gap'] = overfitting_gap
        metrics['n_raw_samples'] = n_raw_samples

        quality_ok, quality_reasons = self._quality_gate(metrics, n_raw_samples)
        metrics['quality_ok'] = quality_ok
        metrics['quality_reasons'] = quality_reasons

        if not quality_ok and not force:
            print(f"\n❌ GATE DE CALIDAD: {'; '.join(quality_reasons)}")
            print("   NO se guarda el modelo; se conserva el artefacto anterior.")
            metrics['saved'] = False
            return metrics

        # Guardar modelo
        print(f"\n💾 Guardando modelo optimizado...")
        joblib.dump(self.model, self.model_path)
        joblib.dump(self.scaler, MODELS_DIR / f"{self.coin}_scaler_optimized.pkl")

        if self.use_feature_selection:
            joblib.dump(self.selected_features, MODELS_DIR / f"{self.coin}_selected_features.pkl")

        # Metadata
        metadata = {
            'coin': self.coin,
            'trained_at': datetime.now().isoformat(),
            'config': config,  # ✅ Config actual (incluye overrides por moneda)
            'use_feature_selection': self.use_feature_selection,
            'n_features_original': len(feature_cols_clean),
            'n_features_selected': len(self.selected_features) if self.use_feature_selection else len(feature_cols_clean),
            'samples': len(X),
            'n_raw_samples': n_raw_samples,
            'metrics': metrics,
            'quality_ok': quality_ok,
            'quality_reasons': quality_reasons,
            'saved': True,
            'is_optimized': True
        }

        with open(self.metadata_path, 'w') as f:
            json.dump(metadata, f, indent=2)

        print(f"   ✅ Modelo guardado en: {self.model_path}")
        metrics['saved'] = True

        return metrics


def run_optimized_training(coin: str, days: int = 90):
    """Ejecutar entrenamiento optimizado para una moneda"""
    
    print(f"\n{'='*60}")
    print(f"🚀 ENTRENAMIENTO OPTIMIZADO - {coin}")
    print(f"{'='*60}")
    
    pipeline = OptimizedMLPipeline(coin, use_feature_selection=True)
    
    # Cargar datos
    df = pipeline.load_data(days)
    
    if df is None or len(df) == 0:
        print(f"❌ No hay datos para {coin}")
        return None
    
    # Entrenar
    metrics = pipeline.train(df)
    
    if 'error' in metrics:
        print(f"❌ Error: {metrics['error']}")
        return None
    
    # Resumen final
    print(f"\n{'='*60}")
    print(f"🏆 RESUMEN - {coin} Optimizado")
    print(f"{'='*60}")
    print(f"Accuracy: {metrics['accuracy']:.2%}")
    print(f"F1 Score: {metrics['f1']:.2%}")
    print(f"CV Score: {metrics['cv_mean']:.2%} (+/- {metrics['cv_std']:.2%})")
    print(f"Overfitting Gap: {metrics['overfitting_gap']:.2%}")
    
    if not metrics.get('saved', False):
        print(f"\n❌ GATE DE CALIDAD: no se guardó el modelo")
        print(f"   Razones: {'; '.join(metrics.get('quality_reasons', [])) or 'desconocidas'}")
    elif metrics['overfitting_gap'] < 0.05:
        print(f"\n✅ OVERFITTING REDUCIDO EXITOSAMENTE")
    else:
        print(f"\n⚠️  Aún hay overfitting, considerar más regularización")
    
    print(f"{'='*60}\n")
    
    return metrics


def run_all_coins_optimized(days: int = 90):
    """Entrenar todas las monedas con configuración optimizada"""
    
    print(f"\n{'='*60}")
    print("🚀 ENTRENAMIENTO OPTIMIZADO - TODAS LAS MONEDAS")
    print(f"{'='*60}\n")
    
    results = {}
    
    for coin in COINS:
        try:
            metrics = run_optimized_training(coin, days)
            if metrics:
                results[coin] = metrics
        except Exception as e:
            print(f"❌ Error con {coin}: {str(e)}")
            continue
    
    # Resumen consolidado
    print(f"\n{'='*60}")
    print("📊 RESUMEN CONSOLIDADO - MODELOS OPTIMIZADOS")
    print(f"{'='*60}")
    print(f"{'Coin':<6} | {'Accuracy':<12} | {'F1 Score':<12} | {'Overfit Gap':<12} | {'Status'}")
    print("-"*70)
    
    for coin, metrics in results.items():
        accuracy = metrics.get('accuracy', 0)
        f1 = metrics.get('f1', 0)
        gap = metrics.get('overfitting_gap', 0)
        saved = metrics.get('saved', False)
        quality_ok = metrics.get('quality_ok', False)
        status = "✅ OK" if (saved and quality_ok and gap < 0.05) else ("⚠️ Calidad/No guardado" if not saved else "⚠️ Overfit")
        
        print(f"{coin:<6} | {accuracy:>9.2%} | {f1:>9.2%} | {gap:>9.2%} | {status}")
    
    print(f"{'='*60}\n")
    
    return results


# ════════════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════════════

if __name__ == "__main__":
    import sys
    import os
    
    if len(sys.argv) > 1 and sys.argv[1] == "--all":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 90
        run_all_coins_optimized(days)
    elif len(sys.argv) > 1:
        coin = sys.argv[1].upper()
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 90
        run_optimized_training(coin, days)
    else:
        print("Uso: python3 ml_pipeline_optimized.py [--all|<COIN>] [days]")
        print("Ejemplo: python3 ml_pipeline_optimized.py BTC 90")
        print("Ejemplo: python3 ml_pipeline_optimized.py --all 60")
