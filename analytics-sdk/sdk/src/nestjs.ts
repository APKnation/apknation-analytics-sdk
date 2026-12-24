import { DynamicModule, Module, OnApplicationBootstrap, OnModuleDestroy, Inject } from '@nestjs/common';
import { Analytics, type AnalyticsConfig } from './index';

@Module({})
export class AnalyticsModule implements OnApplicationBootstrap, OnModuleDestroy {
  constructor(@Inject(Analytics) private readonly analytics: Analytics) {}

  static forRoot(config: AnalyticsConfig): DynamicModule {
    return {
      module: AnalyticsModule,
      providers: [{ provide: Analytics, useValue: new Analytics(config) }],
      exports: [Analytics],
    };
  }

  // After bootstrap: the app may be syncing from its own API, which must be listening soon.
  onApplicationBootstrap(): void {
    setTimeout(() => this.analytics.start(), 5_000).unref();
  }

  onModuleDestroy(): void {
    this.analytics.stop();
  }
}
